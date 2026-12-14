"""Run lifecycle edges: the scheduled watchdog (task 142, N10).

Split out of ``test_run_lifecycle``: a scheduled run that outlives its limit
is stopped like a user Stop with a ``timed_out`` terminal event, chat runs
keep their own limit, and approval waits count toward the limit.
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RunLimits, timed_out_message
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.policy import PolicyStore
from support.run_lifecycle import DUE as _DUE
from support.run_lifecycle import NOW as _NOW
from support.run_lifecycle import desktop_ready as _desktop_ready
from support.run_lifecycle import limits as _limits
from support.run_lifecycle import only_run_id as _only_run_id
from support.run_lifecycle import terminal_events as _terminal_events
from support.run_lifecycle import wait_finished as _wait_finished
from support.waits import HANG_GUARD_SECONDS

# --- N10: scheduled watchdog -----------------------------------------------


class _SlowProvider:
    """Streams one delta, then works for ``delay`` seconds unless cancelled."""

    def __init__(self, tokens: RunTokens, delay: float) -> None:
        self.tokens = tokens
        self.delay = delay
        self.token: str | None = None
        self.cancelled = False
        self.started = asyncio.Event()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.token = mcp.token if mcp is not None else None
        yield TextDelta("working")
        try:
            self.started.set()
            await asyncio.sleep(self.delay)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        yield Done()


def _launcher(
    settings: Settings, provider: _SlowProvider, tokens: RunTokens, limits: RunLimits
) -> RunLauncher:
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
    return RunLauncher(
        settings,
        provider,
        _desktop_ready,
        RunToolAccess(
            "http://127.0.0.1:1/mcp",
            tokens,
            web_search=True,
            policy=PolicyStore(settings.database_path),
        ),
        broker,
        limits,
        SystemClock().now,
        None,
        disabled_keep_awake(),
    )


#: Room for a slow machine to reach the provider before the limit fires: a
#: scheduled run stores its prompt version first and needs 3 to 30 ms for
#: that on a developer Mac. With 0.05 s a slow first run would be timed out
#: before the provider had started, and the test would then find a provider
#: that was never cancelled.
_SCHEDULED_LIMIT_SECONDS = 1.0


async def _wait_started(provider: _SlowProvider, settings: Settings, run_id: str) -> None:
    """Return once the provider works; fail if the run ended before it got there."""
    runs = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not provider.started.is_set():
            run = runs.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                pytest.fail("the run ended before the provider started working")
            await asyncio.sleep(0.01)


def test_a_scheduled_run_past_the_limit_times_out_like_a_stop(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        RunStore(settings.database_path).initialize()
        tokens = RunTokens()
        provider = _SlowProvider(tokens, 60)
        launcher = _launcher(settings, provider, tokens, _limits(60, _SCHEDULED_LIMIT_SECONDS))
        schedule = ScheduleStore(settings.database_path).create(
            ScheduleSpec(prompt="Check the inbox", kind="once", run_at=_DUE), _NOW
        )
        launcher.scheduled(DueSlot(schedule, _DUE))
        run_id = _only_run_id(settings)
        await _wait_started(provider, settings, run_id)
        finished = await _wait_finished(settings, run_id)
        assert finished.status == "error"
        assert _terminal_events(settings, run_id) == [
            {"type": "error", "code": "timed_out", "message": timed_out_message("scheduled")}
        ]
        assert provider.cancelled
        assert provider.token is not None and tokens.resolve(provider.token) is None
        await launcher.close()

    asyncio.run(scenario())


def test_a_chat_run_keeps_its_own_limit_not_the_scheduled_one(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        RunStore(settings.database_path).initialize()
        tokens = RunTokens()
        provider = _SlowProvider(tokens, 0.3)
        launcher = _launcher(settings, provider, tokens, _limits(60, 0.05))
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = launcher.interactive(chat.id, "hi", None, ())
        assert run_id is not None
        finished = await _wait_finished(settings, run_id)
        assert finished.status == "done"
        assert _terminal_events(settings, run_id) == [{"type": "done"}]
        await launcher.close()

    asyncio.run(scenario())


#: Room for a slow machine to reach the gate before the limit fires: the run
#: needs 30 to 100 ms for that on a developer Mac. With 0.2 s a loaded runner
#: timed the run out before it had asked, and the test then found no approval
#: at all.
_APPROVAL_WAIT_LIMIT_SECONDS = 2.0


async def _wait_asked(approvals: ApprovalStore, settings: Settings, run_id: str) -> None:
    """Return once the run has asked for its approval; fail if it ended without asking.

    An approval that already expired counts as asked: the limit can fire
    between two looks at the store.
    """
    runs = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not approvals.list(["pending", "expired"], 10):
            run = runs.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                pytest.fail("the run ended before it asked for approval")
            await asyncio.sleep(0.01)


class _AskingProvider:
    """One risky fixture action through the real gate, then done."""

    def __init__(self, gate: ApprovalGate, tokens: RunTokens) -> None:
        self.gate = gate
        self.tokens = tokens

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        assert mcp is not None
        run = self.tokens.resolve(mcp.token)
        assert run is not None
        await self.gate.check(
            run, "browser_act", ToolTarget("https://mail.example/", "click", "button", "Send reply")
        )
        yield Done()


def test_the_watchdog_counts_approval_waits(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        RunStore(settings.database_path).initialize()
        tokens = RunTokens()
        approvals = ApprovalStore(settings.database_path)
        broker = ApprovalBroker(approvals, 60)
        provider = _AskingProvider(
            ApprovalGate(broker, tokens, PolicyStore(settings.database_path)), tokens
        )
        launcher = RunLauncher(
            settings,
            provider,
            _desktop_ready,
            RunToolAccess(
                "http://127.0.0.1:1/mcp",
                tokens,
                web_search=True,
                policy=PolicyStore(settings.database_path),
            ),
            broker,
            _limits(60, _APPROVAL_WAIT_LIMIT_SECONDS),
            SystemClock().now,
            None,
            disabled_keep_awake(),
        )
        schedule = ScheduleStore(settings.database_path).create(
            ScheduleSpec(
                prompt="Check the inbox", kind="once", run_at=_DUE, approval_mode="ask_risky"
            ),
            _NOW,
        )
        launcher.scheduled(DueSlot(schedule, _DUE))
        run_id = _only_run_id(settings)
        # The limit has to fire while the run waits on the owner.
        await _wait_asked(approvals, settings, run_id)
        finished = await _wait_finished(settings, run_id)
        assert finished.status == "error"
        assert _terminal_events(settings, run_id) == [
            {"type": "error", "code": "timed_out", "message": timed_out_message("scheduled")}
        ]
        assert approvals.list(["pending"], 10) == []
        assert len(approvals.list(["expired"], 10)) == 1
        await launcher.close()

    asyncio.run(scenario())
