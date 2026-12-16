"""Task 374: the injectable public-read loop runs inside Max's existing lifecycle."""

import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager, suppress
from dataclasses import replace
from pathlib import Path
from typing import Literal, NamedTuple

import httpx
import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.web_fetch import WebFetchTools
from maxd.api import run_execute
from maxd.api.go_run import GoToolAccess, GoTools, PublicGoPrompt
from maxd.api.run_execute import RunPlan, execute_run, finish_existing_run, keep_event
from maxd.api.run_stop import RunStopper
from maxd.approvals.broker import ApprovalBroker
from maxd.live.handoff import OwnerControl
from maxd.net.fetch import FetchAuthorizer, Fetched, FetchLimits, WebFetcher
from maxd.providers.base import Error
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.secrets import Secrets
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore, initialize_database
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import Choice, PolicyStore
from maxd.store.run_queue import MessageRun, enqueue
from support.go_wire import GARDEN_QUERY, GARDEN_URL, GardenWire
from support.waits import HANG_GUARD_SECONDS

_LIMITS = FetchLimits(15, 30, 4096, 3)


class _Garden(WebFetcher):
    def __init__(self) -> None:
        super().__init__(frozenset(), _LIMITS)
        self.reads: list[str] = []

    async def get(self, url: str, authorize: FetchAuthorizer | None = None) -> Fetched:
        self.reads.append(url)
        return Fetched(url, 200, "text/plain", "utf-8", b"The garden grows irises.", False, ())


async def _no_pdf(data: bytes) -> str:
    raise AssertionError("This fixture serves text only.")


class _RecordedAccess(GoToolAccess):
    context: RunContext | None = None

    @contextmanager
    def lease(self, run: RunContext) -> Generator[None]:
        self.context = run
        with super().lease(run):
            yield


class _Run(NamedTuple):
    settings: Settings
    record: Run
    access: _RecordedAccess
    broker: ApprovalBroker
    wire: GardenWire
    garden: _Garden
    task: asyncio.Task[None]

    def events(self) -> list[str]:
        return [
            event.type
            for event in RunStore(self.settings.database_path).list_events(self.record.id, 0)
        ]


def _setup(path: Path, choice: Choice) -> tuple[Settings, ApprovalBroker, PolicyStore, Run]:
    settings = Settings(data_dir=path, provider="opencode-go")
    database_path = settings.database_path
    initialize_database(database_path)
    policy = PolicyStore(database_path)
    policy.patch("web_browsing", choice, policy.read().revision)
    broker = ApprovalBroker(ApprovalStore(database_path), HANG_GUARD_SECONDS)
    conversations = ConversationStore(database_path)
    chat = conversations.create_conversation("Synthetic garden")
    assert conversations.update_conversation(chat.id, None, "ask_risky") is not None
    record = enqueue(
        database_path, MessageRun(chat.id, GARDEN_QUERY, "opencode-go", "ask_risky", None)
    )
    assert record is not None and record.approval_mode == "ask_risky"
    return settings, broker, policy, record


@asynccontextmanager
async def _start(
    path: Path, choice: Choice, scope: Literal["public", "private", "wrong_provider"] = "public"
) -> AsyncGenerator[_Run]:
    settings, broker, policy, record = _setup(path, choice)
    access = _RecordedAccess()
    garden = _Garden()
    gate = ApprovalGate(broker, access, policy)
    tools = GoTools(access, WebFetchTools(gate, garden, _no_pdf).registry(), OwnerControl())
    wire = GardenWire()
    plan = RunPlan(
        PublicGoPrompt(GARDEN_QUERY, with_tools=True), tools, keep_event, settings.claude_choice
    )
    if scope == "private":
        plan = replace(plan, finish_private_reply=lambda: "private job")
    if scope == "wrong_provider":
        record = replace(record, provider="claude-subscription")
    async with (
        asyncio.timeout(HANG_GUARD_SECONDS),
        httpx.AsyncClient(transport=httpx.MockTransport(wire.intercept)) as client,
    ):
        provider = OpenCodeGo(
            client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-key"}, None), "fake", ()
        )
        task = asyncio.create_task(
            execute_run(
                settings, provider, broker, record, plan, None, None, False, finish_existing_run
            )
        )
        try:
            yield _Run(settings, record, access, broker, wire, garden, task)
        finally:
            if not task.done():
                task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@pytest.mark.parametrize("choice", ["inherit", "block"])
def test_go_tools_use_real_policy_and_preserve_fences(tmp_path: Path, choice: Choice) -> None:
    async def scenario() -> None:
        async with _start(tmp_path, choice) as run:
            await run.task
            # The web_fetch call records its tool_step (task 548) through
            # the shared dispatch, exactly like an MCP call.
            assert run.events() == ["tool_call", "tool_step", "text_delta", "done"]
            assert len(run.wire.bodies) == 2
            assert not run.broker.store.list(("pending",), 1)
            if choice == "inherit":
                assert run.garden.reads == [GARDEN_URL]
                assert "web_content" in run.wire.bodies[1]
                assert "The garden grows irises." in run.wire.bodies[1]
            else:
                assert not run.garden.reads
                assert "Blocked by permissions" in run.wire.bodies[1]

    asyncio.run(scenario())


def test_stop_expires_go_approval_without_dispatch_or_continuation(tmp_path: Path) -> None:
    async def noop(_run: Run, _error: Error) -> None:
        pass

    async def scenario() -> None:
        async with _start(tmp_path, "ask") as run:
            while not run.broker.store.list(("pending",), 1):
                assert not run.task.done()
                await asyncio.sleep(0)
            assert not run.garden.reads
            assert len(run.wire.bodies) == 1
            stopper = RunStopper(
                run.settings.database_path,
                lambda _run: run.task,
                lambda _task: False,
                lambda _run: None,
                lambda _chat: None,
                noop,
                lambda _run: None,
            )
            assert await stopper.end(run.record.id, Error("interrupted", "Stopped.")) == "stopped"
            # The cancelled approval wait and the stopped call each
            # record a tool_step (task 548) before the terminal error.
            assert run.events() == [
                "tool_call",
                "approval_requested",
                "approval_resolved",
                "tool_step",
                "tool_step",
                "error",
            ]
            assert run.broker.store.list(("expired",), 1)
            assert not run.garden.reads
            assert len(run.wire.bodies) == 1
            assert run.access.context is not None
            assert not run.access.is_live(run.access.context)

    asyncio.run(scenario())


@pytest.mark.parametrize("scope", ["private", "wrong_provider"])
def test_wrong_scope_fails_before_provider_or_gate(
    tmp_path: Path, scope: Literal["private", "wrong_provider"]
) -> None:
    async def scenario() -> None:
        async with _start(tmp_path, "ask", scope) as run:
            await run.task
            assert run.events() == ["error"]
            assert run.access.context is None
            assert not run.wire.bodies
            assert not run.garden.reads

    asyncio.run(scenario())


def test_direct_execution_has_a_total_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_execute, "GO_TOTAL_SECONDS", 0)

    async def scenario() -> None:
        async with _start(tmp_path, "inherit") as run:
            await run.task
            events = RunStore(run.settings.database_path).list_events(run.record.id, 0)
            assert events[-1].data["code"] == "timed_out"
            assert all(event.type != "done" for event in events)
            assert len(run.wire.bodies) <= 1
            assert not run.garden.reads
            assert run.access.context is not None
            assert not run.access.is_live(run.access.context)

    asyncio.run(scenario())
