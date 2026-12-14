"""Accepting a chat idea around its one commit: before it, nothing is left; after it, the chat runs.

The chat, its first message and the queued run commit together. A failure
inside that transaction leaves no chat and the idea open again. A failure
after it never restores the idea, because its chat exists: a transient store
error in the claim is retried on the advance schedule (zero delay here) and
any other error is logged with its cause.
Real SQLite and the real app; the failing claim is the real one behind a counter.
"""

import logging
import sqlite3
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app, run_launch
from maxd.api.run_limits import RUN_LIMITS
from maxd.ideas.models import ChatIdea, StoredIdea
from maxd.ideas.store import IdeaStore
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, Run


class _Provider:
    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta("A shopping list.")
        yield Done()


def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Settings, httpx.Client]:
    """The app with no delay before an advance retry, so no test waits on a clock."""
    monkeypatch.setattr(
        "maxd.api.app.RUN_LIMITS", replace(RUN_LIMITS, advance_retry_seconds=(0.0,))
    )
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, _Provider())
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = cast(
        httpx.Client,
        TestClient(
            app,
            headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
            raise_server_exceptions=False,
        ),
    )
    return settings, client


def _chat_idea(tmp_path: Path) -> tuple[IdeaStore, StoredIdea]:
    store = IdeaStore(tmp_path / "ideas.json")
    store.add(
        [ChatIdea(kind="chat", title="Plan tea", why="You host tea.", prompt="List it")],
        datetime(2026, 12, 13, 9, tzinfo=UTC),
        "Etc/UTC",
    )
    return store, store.list_open()[0]


def _fail_first_claim(monkeypatch: pytest.MonkeyPatch, error: Exception) -> list[str]:
    """Make the first ``claim_next_chat_message`` raise ``error``; later calls are real."""
    calls: list[str] = []
    original = run_launch.claim_next_chat_message

    def claim(path: Path, conversation_id: str, *, include_scheduled: bool) -> Run | None:
        calls.append(conversation_id)
        if len(calls) == 1:
            raise error
        return original(path, conversation_id)

    monkeypatch.setattr(run_launch, "claim_next_chat_message", claim)
    return calls


def _titles(settings: Settings) -> list[str]:
    with sqlite3.connect(settings.database_path) as db:
        return [cast(str, row[0]) for row in db.execute("SELECT title FROM conversations")]


def test_a_claim_failure_after_the_accept_commit_still_runs_the_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    settings, client = _client(tmp_path, monkeypatch)
    store, idea = _chat_idea(tmp_path)
    calls = _fail_first_claim(monkeypatch, sqlite3.OperationalError("database is locked"))
    with client, caplog.at_level(logging.WARNING, logger="maxd.api"):
        accepted = client.post(f"/v1/ideas/{idea.id}/accept")
        assert accepted.status_code == 200
        # The retry is scheduled before the answer leaves, so a missing one
        # fails here and not as a stream that never ends.
        messages = [record.getMessage() for record in caplog.records]
        assert "chat_advance_retry" in messages
        assert "accepted_chat_advance_failed" not in messages
        events = client.get(f"/v1/runs/{accepted.json()['run_id']}/events")
        assert "event: done" in events.text
    assert len(calls) >= 2
    assert idea.id not in [open_idea.id for open_idea in store.list_open()]
    assert _titles(settings).count("Plan tea") == 1


def test_a_defect_after_the_accept_commit_keeps_the_chat_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    settings, client = _client(tmp_path, monkeypatch)
    store, idea = _chat_idea(tmp_path)
    _ = _fail_first_claim(monkeypatch, RuntimeError("fixture defect"))
    with client, caplog.at_level(logging.WARNING, logger="maxd.api"):
        accepted = client.post(f"/v1/ideas/{idea.id}/accept")
        assert accepted.status_code == 200
        body = cast(dict[str, str], accepted.json())
    # The chat exists, so the idea is not offered again beside it.
    assert idea.id not in [open_idea.id for open_idea in store.list_open()]
    assert _titles(settings).count("Plan tea") == 1
    records = [
        record for record in caplog.records if record.getMessage() == "accepted_chat_advance_failed"
    ]
    assert len(records) == 1
    record = records[0]
    assert record.exc_info is not None
    assert "fixture defect" in str(record.exc_info[1])
    assert cast(str, record.__dict__["conversation_id"]) == body["conversation_id"]
    assert cast(str, record.__dict__["run_id"]) == body["run_id"]


def test_a_failure_inside_the_accept_transaction_leaves_no_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, client = _client(tmp_path, monkeypatch)
    store, idea = _chat_idea(tmp_path)
    with client:
        with sqlite3.connect(settings.database_path) as db:
            _ = db.execute(
                "CREATE TRIGGER refuse_messages BEFORE INSERT ON messages"
                " BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        assert client.post(f"/v1/ideas/{idea.id}/accept").status_code == 500
    assert idea.id in [open_idea.id for open_idea in store.list_open()]
    assert "Plan tea" not in _titles(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone() == (0,)
