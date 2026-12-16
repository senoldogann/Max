"""``history_search`` over the imported Chrome history (task 679)."""

import asyncio
import dataclasses
import json
import logging
import sqlite3
from pathlib import Path

import pytest

from maxd.agent.history import ToolUse, digest_tool_uses
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.taint import TOOL_TRUST, taints_conversation
from maxd.agent.tools.history_search import HistorySearchTools
from maxd.agent.tools.registry import ToolResult
from maxd.store import initialize_database
from maxd.tool_step_targets import call_step
from support.gates import FullAutoGate

CANARY = "canary-title-679"


def _run() -> RunContext:
    return RunContext("run-679", "full_auto", None, "chat-679", ConversationTaint(False))


def _seed(db: Path, rows: list[tuple[str, str, str, int]], *, consent: bool = True) -> None:
    initialize_database(db)
    with sqlite3.connect(db) as connection:
        connection.executemany(
            "INSERT INTO chrome_history"
            " (url, title, last_visited_at, visit_count, imported_at, source_profile)"
            " VALUES (?, ?, ?, ?, '2026-12-15T12:00:00+00:00', 'Default')",
            rows,
        )
        if consent:
            connection.execute(
                "INSERT INTO chrome_history_consent (id, enabled, updated_at)"
                " VALUES (1, 1, '2026-12-15T12:00:00+00:00')"
            )


def _search(db: Path, query: str, run: RunContext | None = None) -> ToolResult:
    tools = HistorySearchTools(db, FullAutoGate()).registry()
    return asyncio.run(tools.call(run or _run(), "history_search", {"query": query}))


def test_search_matches_title_and_address_newest_first(tmp_path: Path) -> None:
    db = tmp_path / "test.sqlite"
    _seed(
        db,
        [
            ("https://example.com/old", "Recipe old", "2026-12-01T10:00:00+00:00", 1),
            ("https://recipes.example.org/new", "Dinner", "2026-12-14T10:00:00+00:00", 4),
            ("https://example.com/other", "News", "2026-12-15T10:00:00+00:00", 2),
        ],
    )

    result = _search(db, "recipe")

    assert not result.is_error
    assert result.text.index("recipes.example.org") < result.text.index("example.com/old")
    assert "News" not in result.text
    assert "last visited 2026-12-14, 4 visits" in result.text
    assert "<browser_history nonce=" in result.text


def test_search_returns_at_most_twenty_rows(tmp_path: Path) -> None:
    db = tmp_path / "test.sqlite"
    _seed(
        db,
        [
            (
                f"https://example.com/{day}",
                f"Page {day}",
                f"2026-11-{day + 1:02d}T10:00:00+00:00",
                1,
            )
            for day in range(25)
        ],
    )

    result = _search(db, "page")

    assert result.text.count("- Page ") == 20
    assert "Page 24" in result.text
    assert "Page 4" not in result.text


def test_consent_off_returns_no_rows(tmp_path: Path) -> None:
    db = tmp_path / "test.sqlite"
    _seed(db, [("https://example.com/", CANARY, "2026-12-14T10:00:00+00:00", 1)], consent=False)

    result = _search(db, "canary")

    assert CANARY not in result.text
    assert "example.com" not in result.text
    assert "Chrome history is off" in result.text


def test_planted_title_reaches_no_log_trail_or_digest(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    db = tmp_path / "test.sqlite"
    _seed(db, [("https://example.com/", CANARY, "2026-12-14T10:00:00+00:00", 1)])
    run = _run()

    with caplog.at_level(logging.DEBUG):
        result = _search(db, "canary", run)

    # The title reaches the model, fenced; nowhere else.
    assert CANARY in result.text
    assert CANARY not in caplog.text
    step = call_step(
        "history_search",
        {"query": "canary"},
        outcome="ok",
        reason=None,
        started_at="2026-12-15T12:00:00+00:00",
        duration_ms=1,
    )
    assert step is not None
    assert CANARY not in json.dumps(dataclasses.asdict(step))
    digest = digest_tool_uses([ToolUse("history_search", '{"query": "canary"}', result.text)])
    assert digest is not None
    assert CANARY not in digest
    assert "canary" not in digest
    # Titles are the pages' words: the read taints the conversation.
    assert run.taint.is_set()
    assert TOOL_TRUST["history_search"] == "untrusted"
    assert taints_conversation("history_search")
