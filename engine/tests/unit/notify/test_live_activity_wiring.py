"""Dormant wiring tests (task 617 layer 7): fakes + virtual clock.

Sweep/tick tests: test_live_activity_wiring_sweep.py (layer 8).
"""

import asyncio
from collections.abc import Awaitable, Callable

import pytest
from test_live_activity_delivery import FakeSender, FakeStore

from maxd.notify.live_activity_delivery import LiveActivityDelivery
from maxd.notify.live_activity_plan import RunOrigin
from maxd.notify.live_activity_wiring import LiveActivityWiring
from maxd.notify.sender import Delivery
from maxd.providers.base import Error
from maxd.store.live_activity_tokens import LiveActivityRow, LiveActivityTarget
from maxd.store.runs import Run

NOW = 1_000_000
type Made = tuple[LiveActivityWiring, FakeSender, "Store", "Runs", list[int]]


class Store(FakeStore):
    def __init__(self) -> None:
        super().__init__([LiveActivityTarget(7, "start-token", "sandbox")])
        self.inactive: set[int] = set()
        self.rows_fail = False

    def activity_rows(self) -> list[LiveActivityRow]:
        if self.rows_fail:
            raise RuntimeError("store down")
        return super().activity_rows()

    def prune_inactive_activities(self) -> int:
        before = len(self.rows)
        self.rows = [r for r in self.rows if r.device_id not in self.inactive]
        return before - len(self.rows)


class Runs:
    def __init__(self) -> None:
        self.runs: dict[str, Run] = {}
        self.events: dict[str, list[str]] = {}
        self.errors: dict[str, Error] = {}

    def add(self, run_id: str, status: str = "running", events: list[str] | None = None) -> Run:
        run = Run(run_id, f"chat-{run_id}", status, "2026-12-15T00:00:00Z", None)
        self.runs[run_id], self.events[run_id] = run, events or []
        return run

    def get_run(self, run_id: str) -> Run | None:
        return self.runs.get(run_id)

    def event_types(self, run_id: str) -> list[str]:
        return list(self.events.get(run_id, []))

    def terminal_error(self, run_id: str) -> Error | None:
        return self.errors.get(run_id)


def make(
    script: list[Delivery | Exception] | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> Made:
    sender, store, runs, clock = FakeSender(script or []), Store(), Runs(), [NOW]
    delivery = LiveActivityDelivery(sender, store, lambda: clock[0])
    return (
        LiveActivityWiring(delivery, store, runs, lambda: clock[0], sleep=sleep),
        sender,
        store,
        runs,
        clock,
    )


def spawn(
    w: LiveActivityWiring, runs: Runs, run_id: str, kind: RunOrigin = "chat", visible: bool = True
) -> bool:
    return w.spawned(runs.add(run_id), kind, visible)


def test_lifecycle_asking_resolution_end_and_ineligible_spawns() -> None:
    async def scenario() -> None:
        wiring, sender, store, runs, _ = make()
        assert spawn(wiring, runs, "run-1")
        assert not spawn(wiring, runs, "run-tidy", "tidy")
        assert not spawn(wiring, runs, "run-private", "scheduled", visible=False)
        assert wiring.is_desired("run-1") and not wiring.is_desired("run-tidy")
        await wiring.pump()
        store.rows.append(LiveActivityRow(7, "run-1", "update-1", "sandbox"))
        runs.events["run-1"] = ["tool_step", "approval_requested"]
        await wiring.pump()
        runs.events["run-1"].append("approval_resolved")
        await wiring.pump()
        runs.add("run-1", "done", [*runs.events["run-1"], "done"])
        await wiring.pump()
        assert sender.events() == ["start", "update", "update", "end"]
        assert [aps["content-state"] for _, aps in sender.sent] == [
            {"phase": "starting", "stepCount": 0},
            {"phase": "asking", "stepCount": 1, "askKind": "approval"},
            {"phase": "working", "stepCount": 1},
            {"phase": "done", "stepCount": 1},
        ]
        assert sender.sent[-1][1]["dismissal-date"] == NOW + 900
        assert store.rows == [] and store.deleted == [(7, "run-1")]

    asyncio.run(scenario())


def test_supersede_then_pruned_desired_run_ends_silently() -> None:
    async def scenario() -> None:
        wiring, sender, store, runs, _ = make()
        spawn(wiring, runs, "run-1")
        await wiring.pump()
        store.rows.append(LiveActivityRow(7, "run-1", "update-1", "sandbox"))
        spawn(wiring, runs, "run-2", "scheduled")
        await wiring.pump()
        assert sender.events() == ["start", "end", "start"]
        assert sender.sent[1][1]["dismissal-date"] == NOW  # superseded: no linger
        store.rows.append(LiveActivityRow(7, "run-2", "update-2", "sandbox"))
        del runs.runs["run-2"]  # conversation deleted under the desired run
        await wiring.pump()
        assert sender.events() == ["start", "end", "start", "end"]
        assert sender.sent[-1][1]["content-state"] == {"phase": "stopped", "stepCount": 0}
        assert store.rows == [] and not wiring.needs_pump()

    asyncio.run(scenario())


def test_late_update_token_gets_orphan_end_within_grace() -> None:
    async def scenario() -> None:
        wiring, sender, store, runs, clock = make()
        spawn(wiring, runs, "run-1")
        await wiring.pump()  # start; update token not uploaded yet
        runs.add("run-1", "done", ["done"])
        await wiring.pump()  # planner forgets: nothing to end yet
        assert sender.events() == ["start"] and wiring.needs_pump()
        store.rows.append(LiveActivityRow(7, "run-1", "late-token", "sandbox"))
        await wiring.pump()
        assert sender.events() == ["start", "end"] and sender.sent[-1][0] == "late-token"
        assert sender.sent[-1][1]["dismissal-date"] == NOW + 900 and store.rows == []
        clock[0] += 901
        assert not wiring.needs_pump()  # grace over; sweep owns any later row

    asyncio.run(scenario())


def test_an_eligible_run_without_a_conversation_is_refused_loudly() -> None:
    """Found by basedpyright after main made ``Run.conversation_id`` nullable."""
    wiring, _, _, _, _ = make()
    run = Run("run-x", None, "running", "2026-12-15T00:00:00Z", None)
    with pytest.raises(ValueError, match="run-x"):
        wiring.spawned(run, "chat", True)
    assert not wiring.is_desired("run-x")
