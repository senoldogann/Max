"""Wiring tests named by review-424-r4 F2/F10 (task 321, msg 4010)."""

import asyncio
import logging
import threading
import time
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from maxd import main as main_module
from maxd.agent.tools.registry import ToolRegistry
from maxd.api import conversations as conversations_module
from maxd.api.conversations import register_conversations
from maxd.approvals.presentation_wire import presentation_from_json
from maxd.run_watchers import RunWatchers
from maxd.settings import Settings
from maxd.shell import runner as runner_module
from maxd.shell.output import OutputWindow
from maxd.shell.runner import ShellRunner
from maxd.store import ConversationStore, RunStore, initialize_database
from maxd.store.attachments import AttachmentStore


def test_a_legacy_presentation_row_without_kind_derives_it() -> None:
    """review-424-r4 F10: a stored row from before the kind field reads
    command rows as command and everything else as detail, and an
    unknown stored kind derives the same way."""
    stored = presentation_from_json(
        {
            "title_key": "generic",
            "icon": "generic",
            "details": [
                {"label": "Command", "value": "rm x"},
                {"label": "Command 1/2", "value": "rm"},
                {"label": "Folder", "value": "/tmp"},
                {"label": "Site", "value": "example.com", "kind": "weird"},
            ],
        }
    )
    assert stored is not None
    assert [detail.kind for detail in stored.details] == [
        "command",
        "command",
        "detail",
        "detail",
    ]


def test_the_delete_route_deletes_off_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-424-r4 F2/F10: DELETE /v1/conversations/{id} runs the
    SQLite delete in a thread (not on the event loop), answers 204,
    kills the chat's shell jobs through the callback, and 404s an
    unknown id without calling it."""
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    conversations = ConversationStore(database)
    chat = conversations.create_conversation(None)
    deleted: list[str] = []
    callback_threads: list[int] = []
    delete_threads: list[int] = []
    real_delete = conversations_module.delete_conversation_rows

    def recording_delete(*args: object) -> str:
        delete_threads.append(threading.get_ident())
        return cast(str, real_delete(*args))  # type: ignore[arg-type]

    async def chat_deleted(conversation_id: str) -> None:
        deleted.append(conversation_id)
        callback_threads.append(threading.get_ident())

    monkeypatch.setattr(conversations_module, "delete_conversation_rows", recording_delete)
    app = FastAPI()
    router = APIRouter()
    register_conversations(
        router,
        conversations,
        RunStore(database),
        AttachmentStore(database, tmp_path / "attachments"),
        chat_deleted,
    )
    app.include_router(router)
    with cast(httpx.Client, TestClient(app)) as client:
        response = client.delete(f"/v1/conversations/{chat.id}")
        missing = client.delete("/v1/conversations/nope")
    assert response.status_code == 204
    assert missing.status_code == 404
    assert deleted == [chat.id]
    assert conversations.get_conversation(chat.id) is None
    # The delete ran in a worker thread; the callback ran on the loop.
    assert delete_threads and callback_threads
    assert delete_threads[0] != callback_threads[0]


def test_the_detached_job_log_carries_the_job_id_as_a_field(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """review-424-r4 F10: the detached-descendant warning puts the job
    id in log ``extra``, never interpolated into the message."""
    monkeypatch.setattr(runner_module, "kill_tree", lambda pid, reaped=False: True)  # type: ignore[arg-type]

    class HeldProcess:
        pid = 424242
        returncode = None

        async def wait(self) -> int:
            return 0

    async def scenario() -> None:
        runner = ShellRunner(
            helper_path=lambda: None,
            home=tmp_path,
            data_dir=tmp_path,
            shell_path="/bin/sh",
            sandbox_exec="/usr/bin/sandbox-exec",
            login_env={},
        )
        job = runner_module._Job(  # type: ignore[attr-defined]
            "job-abc",
            cast("asyncio.subprocess.Process", HeldProcess()),
            OutputWindow(),
            asyncio.create_task(asyncio.sleep(0)),
            time.monotonic(),
            owner="chat",
        )
        runner._jobs[job.job_id] = job  # type: ignore[attr-defined]
        await runner.close()

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())
    records = [record for record in caplog.records if "detached" in record.getMessage()]
    assert len(records) == 1
    assert records[0].job_id == "job-abc"  # type: ignore[attr-defined]
    assert "job-abc" not in records[0].getMessage()


class _FakeShellTools:
    def __init__(self) -> None:
        self.closed = 0

    def registry(self) -> ToolRegistry:
        return ToolRegistry(())

    async def close(self) -> None:
        self.closed += 1


@pytest.mark.parametrize("serve_fails", [False, True])
def test_main_shares_one_shell_tools_and_closes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, serve_fails: bool
) -> None:
    """review-424-r4 F10: _run_claude passes the same shell tools to the
    tool registry and the app (so chat delete kills its jobs) and
    closes them at shutdown, even when serving raises."""
    settings = Settings.from_env({"MAX_DATA_DIR": str(tmp_path)})
    initialize_database(settings.database_path)
    fake = _FakeShellTools()
    seen: dict[str, object] = {}

    def fake_registry(*args: object, **kwargs: object) -> ToolRegistry:
        seen["registry"] = kwargs.get("shell_tools")
        return ToolRegistry(())

    def fake_app(*args: object, **kwargs: object) -> FastAPI:
        seen["app"] = args[-1] if args else kwargs.get("shell_tools")
        app = FastAPI()
        app.state.run_watchers = RunWatchers()
        return app

    async def fake_serve(_settings: Settings, _app: FastAPI) -> None:
        if serve_fails:
            raise RuntimeError("serve failed")

    monkeypatch.setattr(main_module, "_claude_executable", lambda: tmp_path / "claude")

    def fake_shell_tools(_settings: Settings, _gate: object) -> _FakeShellTools:
        return fake

    monkeypatch.setattr(main_module, "_shell_tools", fake_shell_tools)
    monkeypatch.setattr(main_module, "tool_registry", fake_registry)
    monkeypatch.setattr(main_module, "create_app_with_maintenance", fake_app)
    monkeypatch.setattr(main_module, "_serve", fake_serve)

    async def scenario() -> None:
        await main_module._run_claude(  # type: ignore[attr-defined]
            settings, main_module.ClaudeConfig(tmp_path)
        )

    if serve_fails:
        with pytest.raises(RuntimeError, match="serve failed"):
            asyncio.run(scenario())
    else:
        asyncio.run(scenario())
    assert seen["registry"] is fake
    assert seen["app"] is fake
    assert fake.closed == 1
