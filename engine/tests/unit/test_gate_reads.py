"""The gate's per-step database reads (task 397, found in review of PR #329).

``check`` and ``live`` used to open a connection per read, on the
event loop: a locked database would hold the loop for the busy
timeout. Each now reads the policy and the run state in one
statement on one connection, off the loop.
"""

import asyncio
import sqlite3
import threading
from collections.abc import Callable, Generator
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget, refusal_off_loop
from maxd.approvals.broker import ApprovalAnswer, ApprovalBroker
from maxd.approvals.types import ApprovalRequest
from maxd.store import ConversationStore, initialize_database
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import CategoryId, PolicyStore
from support.waits import HANG_GUARD_SECONDS

_CLICK = ToolTarget("https://example.test/", "click", "button", "Count")


def _gate(
    tmp_path: Path, *, policy_db: Path | None = None
) -> tuple[ApprovalGate, RunContext, Path]:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    if policy_db is not None:
        initialize_database(policy_db)
    tokens = RunTokens()
    run = RunContext("gate-reads-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    tokens.mint(run)
    conversation = ConversationStore(database).create_conversation("gate reads")
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            (run.run_id, conversation.id, "running", "2026-12-13T00:00:00+00:00"),
        )
    broker = ApprovalBroker(ApprovalStore(database), 30)
    gate = ApprovalGate(broker, tokens, PolicyStore(policy_db or database))
    return gate, run, database


@contextmanager
def _counting_connects(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[Callable[[], list[int]]]:
    """Record the thread of every sqlite connect until the block ends."""
    threads: list[int] = []
    real_connect = sqlite3.connect

    def counting(*args: object, **kwargs: object) -> sqlite3.Connection:
        threads.append(threading.get_ident())
        return real_connect(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(sqlite3, "connect", counting)
    try:
        yield lambda: list(threads)
    finally:
        threads.clear()


def test_check_live_and_refusal_each_open_one_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate, run, _ = _gate(tmp_path)

    async def scenario() -> None:
        await gate.check(run, "browser_act", _CLICK)  # warm the store
        with _counting_connects(monkeypatch) as connects:
            decision = await gate.check(run, "browser_act", _CLICK)
            assert decision.allowed
            assert len(connects()) == 1
            assert await refusal_off_loop(decision, "denied") is None
            assert len(connects()) == 2
            assert decision.live is not None and decision.live()
            assert len(connects()) == 3

    asyncio.run(scenario())


def test_gate_reads_run_off_the_event_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gate, run, _ = _gate(tmp_path)

    async def scenario() -> None:
        await gate.check(run, "browser_act", _CLICK)
        loop_thread = threading.get_ident()
        with _counting_connects(monkeypatch) as connects:
            decision = await gate.check(run, "browser_act", _CLICK)
            assert await refusal_off_loop(decision, "denied") is None
            threads = connects()
            assert threads
            assert loop_thread not in threads

    asyncio.run(scenario())


def test_locked_database_waits_off_the_loop(tmp_path: Path) -> None:
    """The check waits for the lock in its thread; the loop keeps running.

    Before task 397 the read ran on the loop: the ticker below could
    not run until the busy timeout refused the check as unreadable.
    """
    gate, run, database = _gate(tmp_path)

    async def scenario() -> None:
        await gate.check(run, "browser_act", _CLICK)
        locker = sqlite3.connect(database)
        locker.execute("PRAGMA locking_mode=EXCLUSIVE")
        locker.execute("BEGIN IMMEDIATE")
        locker.execute("UPDATE permission_policy SET revision = revision WHERE id = 1")
        ticked = asyncio.Event()

        async def ticker() -> None:
            await asyncio.sleep(0.01)
            ticked.set()

        tick = asyncio.create_task(ticker())
        check = asyncio.create_task(gate.check(run, "browser_act", _CLICK))
        try:
            await asyncio.wait_for(ticked.wait(), HANG_GUARD_SECONDS)
        finally:
            locker.rollback()
            locker.close()
        decision = await asyncio.wait_for(check, HANG_GUARD_SECONDS)
        await tick
        assert decision.allowed

    asyncio.run(scenario())


def test_missing_policy_row_fails_closed_without_raising(tmp_path: Path) -> None:
    gate, run, database = _gate(tmp_path)

    async def scenario() -> None:
        allowed = await gate.check(run, "browser_act", _CLICK)
        assert allowed.allowed and allowed.live is not None
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("DELETE FROM permission_policy WHERE id = 1")
        assert not allowed.live()
        refused = await gate.check(run, "browser_act", _CLICK)
        assert not refused.allowed
        assert "permission policy is unreadable" in refused.reason

    asyncio.run(scenario())


def test_gate_over_two_databases_keeps_separate_reads(tmp_path: Path) -> None:
    """No production wiring splits the stores; the fallback stays correct."""
    gate, run, _ = _gate(tmp_path, policy_db=tmp_path / "policy.sqlite3")

    async def scenario() -> None:
        decision = await gate.check(run, "browser_act", _CLICK)
        assert decision.allowed
        assert decision.live is not None and decision.live()

    asyncio.run(scenario())


def test_clipboard_read_asks_in_full_auto_and_write_rechecks_taint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 610: Full Auto cannot skip a read card or tainted write card."""
    gate, run, _ = _gate(tmp_path)
    seen: list[ApprovalRequest] = []

    async def allow(_broker: ApprovalBroker, request: ApprovalRequest) -> ApprovalAnswer:
        seen.append(request)
        return ApprovalAnswer("allowed")

    monkeypatch.setattr(ApprovalBroker, "request", allow)
    target = ToolTarget("", "clipboard access")

    async def scenario() -> None:
        assert (await gate.check(run, "desktop_clipboard_read", target)).allowed
        still_clean = await gate.check(run, "desktop_clipboard_write", target)
        assert still_clean.allowed and still_clean.live is not None
        assert [card.tool for card in seen] == ["desktop_clipboard_read"]
        run.taint.mark()
        assert not still_clean.live()
        assert (await gate.check(run, "desktop_clipboard_write", target)).allowed
        assert set(seen[-1].categories) == {"desktop_control", "send"}
        assert seen[-1].category == "send"

    asyncio.run(scenario())


@pytest.mark.parametrize("category", ["desktop_control", "send"])
def test_either_block_denies_a_tainted_clipboard_write(
    tmp_path: Path, category: CategoryId
) -> None:
    """Task 610: an explicit write must pass both applicable policy categories."""
    gate, run, database = _gate(tmp_path)
    policy = PolicyStore(database)
    policy.patch(category, "block", policy.read().revision)
    run.taint.mark()
    decision = asyncio.run(
        gate.check(run, "desktop_clipboard_write", ToolTarget("", "replace clipboard"))
    )
    assert not decision.allowed and category in decision.reason


def test_drag_preserves_block_on_either_endpoint_and_asks_if_unclassified(tmp_path: Path) -> None:
    """Task 610: a drag may not bypass a permission that blocks one of its endpoints."""
    gate, run, database = _gate(tmp_path)
    policy = PolicyStore(database)
    policy.patch("delete", "block", policy.read().revision)

    async def scenario() -> None:
        decision = await gate.check(
            run,
            "desktop_act",
            ToolTarget(
                "",
                "drag",
                "AXButton",
                "Delete item",
                desktop_destination=("AXButton", "Send document"),
            ),
        )
        assert not decision.allowed and "delete" in decision.reason
        policy.patch("send", "ask", policy.read().revision)
        unknown = ToolTarget(
            "", "drag", "AXRow", "item", desktop_destination=("AXRow", "destination")
        )
        assert gate.asks_for_risk(run, "desktop_act", unknown)

    asyncio.run(scenario())
