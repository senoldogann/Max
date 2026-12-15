"""A run that changes SOUL.md pushes once, with a fixed title and no file text.

The real memory tools, notifier and device store; a recording sender stands
in for APNs, so nothing here needs a key or a network.
"""

import asyncio
from pathlib import Path
from typing import cast

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFile, MemoryFiles
from maxd.notify.notifier import PushNotifier
from maxd.notify.sender import Delivery, PushOptions
from maxd.run_watchers import RunWatchers
from maxd.settings import PushEnvironment, Settings
from maxd.store import DeviceTokenStore
from maxd.store.goals import ScheduleStore
from maxd.store.push_preferences import PushPreferenceStore
from support.gates import FullAutoGate


class _RecordingSender:
    def __init__(self) -> None:
        self.sent: list[JsonObject] = []

    async def send(
        self,
        device_token: str,
        environment: PushEnvironment,
        options: PushOptions,
        payload: JsonObject,
    ) -> Delivery:
        self.sent.append(payload)
        return "sent"

    async def aclose(self) -> None:
        return None


def test_a_run_that_changes_soul_pushes_once_without_its_text(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        files.ensure_seeded()
        devices = DeviceTokenStore(settings.database_path)
        devices.initialize()
        device_id = devices.device_id(devices.create_device_token("fixture phone"))
        assert device_id is not None
        devices.set_push_token(device_id, "ab" * 32, "sandbox")
        sender = _RecordingSender()
        notifier = PushNotifier(
            sender,
            devices,
            ScheduleStore(settings.database_path),
            600.0,
            RunWatchers(),
            PushPreferenceStore(settings.database_path),
        )
        tools = MemoryTools(
            files, FullAutoGate(), tmp_path / "memory-backups", tmp_path / "maxd.sqlite3"
        )
        tools.on_soul_change(notifier.soul_changed)
        registry = tools.registry()

        async def write(run: RunContext, file: MemoryFile, line: str) -> None:
            current = files.snapshot(file)
            content = current.data.decode("utf-8") + f"- {line}\n"
            arguments: JsonObject = {"file": file, "revision": current.revision, "content": content}
            assert not (await registry.call(run, "memory_write", arguments)).is_error

        first = RunContext("run-1", "full_auto", None, "fixture-chat", ConversationTaint(False))
        second = RunContext("run-2", "full_auto", None, "fixture-chat", ConversationTaint(False))
        await write(first, "soul", "Secret soul line one.")
        await write(first, "soul", "Secret soul line two.")
        # Task 543: MEMORY.md goes through memory_edit/append, never a push.
        appended = await registry.call(first, "memory_append", {"text": "A memory fact."})
        assert not appended.is_error
        await write(second, "soul", "Secret soul line three.")
        await notifier.wait_idle()

        assert [payload["run_id"] for payload in sender.sent] == ["run-1", "run-2"]
        assert all(payload["kind"] == "soul_changed" for payload in sender.sent)
        envelopes = [cast(JsonObject, payload["aps"]) for payload in sender.sent]
        assert [aps["thread-id"] for aps in envelopes] == ["fixture-chat", "fixture-chat"]
        assert all(aps["interruption-level"] == "active" for aps in envelopes)
        assert "Secret" not in str(sender.sent)

    asyncio.run(scenario())
