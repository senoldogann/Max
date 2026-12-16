"""The launcher holds keep-awake while runs are active (task 250, item 4).

Done, stopped and shutdown-cancelled runs all release the assertion, and
concurrent runs take it once.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from pathlib import Path

from maxd.api.run_launch import RunLauncher
from maxd.api.run_limits import RUN_LIMITS
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import KeepAwake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
from maxd.store.approvals import ApprovalStore
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS


class _Assertion:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def take(self) -> int:
        self.calls.append("take")
        return 0

    def release(self) -> int:
        self.calls.append("release")
        return 0


class _Provider:
    """Answers at once, except prompts starting with ``wait`` hold."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.release = asyncio.Semaphore(0)

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        prompt = owner_text(messages[-1])
        self.started.append(prompt)
        yield TextDelta("working")
        if prompt.startswith("wait"):
            await self.release.acquire()
        yield Done()


def _launcher(
    tmp_path: Path, provider: _Provider, assertion: _Assertion
) -> tuple[Settings, RunLauncher]:
    settings = Settings(data_dir=tmp_path)
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    launcher = RunLauncher(
        settings,
        provider,
        lambda: None,
        None,
        ApprovalBroker(ApprovalStore(settings.database_path), 60),
        RUN_LIMITS,
        SystemClock().now,
        None,
        KeepAwake(assertion, None),
    )
    return settings, launcher


async def _until(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not check():
            await asyncio.sleep(0.01)


def test_concurrent_runs_take_once_and_the_last_one_releases(tmp_path: Path) -> None:
    assertion = _Assertion()
    provider = _Provider()

    async def scenario() -> None:
        settings, launcher = _launcher(tmp_path, provider, assertion)
        chats = ConversationStore(settings.database_path)
        first = chats.create_conversation("one")
        second = chats.create_conversation("two")
        assert launcher.interactive(first.id, "wait one", None, ()) is not None
        assert launcher.interactive(second.id, "wait two", None, ()) is not None
        await _until(lambda: len(provider.started) == 2)
        assert assertion.calls == ["take"]
        provider.release.release()
        provider.release.release()
        await _until(lambda: assertion.calls == ["take", "release"])
        await launcher.close()
        assert assertion.calls == ["take", "release"]

    asyncio.run(scenario())


def test_a_stopped_run_releases(tmp_path: Path) -> None:
    assertion = _Assertion()
    provider = _Provider()

    async def scenario() -> None:
        settings, launcher = _launcher(tmp_path, provider, assertion)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = launcher.interactive(chat.id, "wait here", None, ())
        assert run_id is not None
        await _until(lambda: len(provider.started) == 1)
        assert assertion.calls == ["take"]
        assert await launcher.stop(run_id, reason="owner") == "stopped"
        await _until(lambda: assertion.calls == ["take", "release"])
        await launcher.close()

    asyncio.run(scenario())


def test_engine_shutdown_releases_while_a_run_is_active(tmp_path: Path) -> None:
    assertion = _Assertion()
    provider = _Provider()

    async def scenario() -> None:
        settings, launcher = _launcher(tmp_path, provider, assertion)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        assert launcher.interactive(chat.id, "wait here", None, ()) is not None
        await _until(lambda: len(provider.started) == 1)
        assert assertion.calls == ["take"]
        await launcher.close()
        assert assertion.calls == ["take", "release"]

    asyncio.run(scenario())
