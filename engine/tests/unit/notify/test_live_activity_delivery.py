"""Scripted-sender tests for the dormant Live Activity delivery (task 617 slice 2b).

Backoff tests: test_live_activity_delivery_backoff.py; review: layer 6.
"""

import asyncio
from collections.abc import Callable
from typing import cast

from maxd.json_types import JsonObject, JsonValue
from maxd.notify.live_activity import LiveActivityState
from maxd.notify.live_activity_delivery import LiveActivityDelivery
from maxd.notify.live_activity_plan import ActivityCandidate, RunOrigin
from maxd.notify.sender import Delivery, PushOptions
from maxd.settings import PushEnvironment
from maxd.store.live_activity_tokens import LiveActivityRow, LiveActivityTarget

NOW = 1_000_000


class FakeSender:
    def __init__(self, script: list[Delivery | Exception]) -> None:
        self.script = script
        self.sent: list[tuple[str, dict[str, JsonValue]]] = []
        self.calls: list[tuple[str, PushEnvironment, PushOptions, JsonObject]] = []
        self.hook: Callable[[dict[str, JsonValue]], None] | None = None

    async def send(
        self,
        device_token: str,
        environment: PushEnvironment,
        options: PushOptions,
        payload: JsonObject,
    ) -> Delivery:
        aps = cast("dict[str, JsonValue]", payload["aps"])
        self.sent.append((device_token, aps))
        self.calls.append((device_token, environment, options, payload))
        if self.hook is not None:
            self.hook(aps)  # observe() landing mid-await, for race tests
        outcome = self.script.pop(0) if self.script else "sent"
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def aclose(self) -> None:
        pass

    def events(self) -> list[JsonValue]:
        return [aps["event"] for _, aps in self.sent]


class FakeStore:
    def __init__(self, starts: list[LiveActivityTarget]) -> None:
        self.starts = starts
        self.rows: list[LiveActivityRow] = []
        self.deleted: list[tuple[int, str]] = []
        self.forgotten: list[str] = []
        self.delete_failures = 0
        self.delete_attempts = 0

    def start_targets(self) -> list[LiveActivityTarget]:
        return list(self.starts)

    def activity_rows(self) -> list[LiveActivityRow]:
        return list(self.rows)

    def delete_activity(self, device_id: int, run_id: str) -> None:
        self.delete_attempts += 1
        if self.delete_failures:
            self.delete_failures -= 1
            raise RuntimeError("delete failed")
        self.deleted.append((device_id, run_id))
        self.rows = [r for r in self.rows if (r.device_id, r.run_id) != (device_id, run_id)]

    def forget_start_token(self, token: str) -> None:
        self.forgotten.append(token)
        self.starts = [s for s in self.starts if s.token != token]


def candidate(
    run_id: str = "run-1",
    state: LiveActivityState | None = None,
    *,
    sequence: int = 1,
    origin: RunOrigin = "chat",
) -> ActivityCandidate:
    return ActivityCandidate(
        run_id, f"chat-{run_id}", sequence, origin, True, state or LiveActivityState("working", 1)
    )


def make(
    script: list[Delivery | Exception] | None = None, *, start: bool = True
) -> tuple[LiveActivityDelivery, FakeSender, FakeStore, list[int]]:
    sender = FakeSender(script or [])
    store = FakeStore([LiveActivityTarget(7, "start-token", "sandbox")] if start else [])
    clock = [NOW]
    return LiveActivityDelivery(sender, store, lambda: clock[0]), sender, store, clock


def test_start_asking_end_deletes_the_row() -> None:
    async def scenario() -> None:
        delivery, sender, store, clock = make()
        delivery.observe(candidate(state=LiveActivityState("starting")))
        await delivery.reconcile()
        store.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        clock[0] += 5
        delivery.observe(candidate(state=LiveActivityState("asking", 1, "approval")))
        await delivery.reconcile()
        clock[0] += 5
        delivery.observe(candidate(state=LiveActivityState("done", 2)))
        await delivery.reconcile()
        assert sender.events() == ["start", "update", "end"]
        targets = [(t, e, o.collapse_id) for t, e, o, _ in sender.calls]
        assert (
            targets
            == [("start-token", "sandbox", "run-1")] + [("update-run-1", "sandbox", "run-1")] * 2
        )
        assert [o.expiration for _, _, o, _ in sender.calls] == [NOW + 900, NOW + 905, NOW + 910]
        assert [o.push_type for _, _, o, _ in sender.calls] == ["liveactivity"] * 3
        assert [o.priority for _, _, o, _ in sender.calls] == [10, 10, 10]
        assert sender.sent[0][1]["attributes"] == {"runID": "run-1", "conversationID": "chat-run-1"}
        states = [aps["content-state"] for _, aps in sender.sent]
        assert states == [
            {"phase": "starting", "stepCount": 0},
            {"phase": "asking", "stepCount": 1, "askKind": "approval"},
            {"phase": "done", "stepCount": 2},
        ]
        assert sender.sent[-1][1]["dismissal-date"] == clock[0] + 900
        assert store.deleted == [(7, "run-1")] and store.rows == [] and not delivery.active

    asyncio.run(scenario())


def test_nothing_sent_without_token_or_for_ineligible_or_unuploaded_end() -> None:
    async def scenario() -> None:
        delivery, sender, _, _ = make(start=False)
        delivery.observe(candidate())
        await delivery.reconcile()
        delivery2, sender2, store2, _ = make()
        assert not delivery2.observe(candidate(origin="tidy"))
        await delivery2.reconcile()
        assert sender.sent == sender2.sent == []
        delivery2.observe(candidate())
        await delivery2.reconcile()
        delivery2.observe(candidate(state=LiveActivityState("failed", 1)))
        await delivery2.reconcile()  # no update token ever: forget, no end push
        assert sender2.events() == ["start"]
        assert store2.deleted == [(7, "run-1")] and not delivery2.active

    asyncio.run(scenario())
