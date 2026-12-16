"""Failure-backoff tests for Live Activity delivery (task 617 layer 5).

Review pins: asking bypass, doubling/cap/reset, failed supersede end.
"""

import asyncio

from test_live_activity_delivery import candidate, make

from maxd.notify.live_activity import LiveActivityState
from maxd.store.live_activity_tokens import LiveActivityRow


def test_failed_start_backs_off_then_replans() -> None:
    async def scenario() -> None:
        delivery, sender, _, clock = make(["failed", RuntimeError("boom")])
        delivery.observe(candidate())
        await delivery.reconcile()
        clock[0] += 10
        await delivery.reconcile()
        assert len(sender.sent) == 1  # backing off, nothing recorded
        clock[0] += 21
        await delivery.reconcile()  # sender raises: caught, still nothing recorded
        clock[0] += 61
        await delivery.reconcile()
        assert sender.events() == ["start", "start", "start"]

    asyncio.run(scenario())


def test_failed_end_keeps_the_row_and_retries() -> None:
    async def scenario() -> None:
        delivery, sender, store, clock = make(["sent", "failed", "failed"])
        delivery.observe(candidate())
        await delivery.reconcile()
        store.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        delivery.observe(candidate(state=LiveActivityState("done", 1)))
        await delivery.reconcile()
        await delivery.reconcile()  # end bypasses the backoff once
        await delivery.reconcile()  # ...but not twice
        assert sender.events() == ["start", "end", "end"]
        assert store.rows and store.deleted == []
        clock[0] += 61
        await delivery.reconcile()
        assert sender.events()[-1] == "end" and store.deleted == [(7, "run-1")]

    asyncio.run(scenario())


def test_asking_bypasses_the_backoff_once() -> None:
    async def scenario() -> None:
        delivery, sender, _, clock = make(["failed", "failed"])
        delivery.observe(candidate())
        await delivery.reconcile()
        delivery.observe(candidate(state=LiveActivityState("asking", 1, "approval")))
        await delivery.reconcile()  # asking bypasses, at once
        assert sender.events() == ["start", "start"]
        assert sender.sent[-1][1]["content-state"] == {
            "phase": "asking",
            "stepCount": 1,
            "askKind": "approval",
        }
        await delivery.reconcile()  # ...but not twice in one streak
        assert len(sender.sent) == 2
        clock[0] += 61  # second failure backed off 60 s
        await delivery.reconcile()
        assert sender.events() == ["start", "start", "start"]

    asyncio.run(scenario())


def test_backoff_doubles_caps_and_resets_on_success() -> None:
    async def scenario() -> None:
        delivery, sender, store, clock = make(
            ["failed", "failed", "failed", "failed", "failed", "failed"]
        )
        delivery.observe(candidate())
        await delivery.reconcile()
        attempts = 1
        for delay in (30, 60, 120, 240, 300):  # doubling, then the 5 min cap
            clock[0] += delay - 1
            await delivery.reconcile()
            assert len(sender.sent) == attempts
            clock[0] += 1
            await delivery.reconcile()
            attempts += 1
            assert len(sender.sent) == attempts
        clock[0] += 299  # capped at 300, not 480
        await delivery.reconcile()
        assert len(sender.sent) == 6
        clock[0] += 1
        await delivery.reconcile()  # success resets the streak
        assert len(sender.sent) == 7
        store.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        sender.script.append("failed")
        clock[0] += 30  # progress throttle
        delivery.observe(candidate(state=LiveActivityState("working", 2)))
        await delivery.reconcile()
        assert len(sender.sent) == 8
        clock[0] += 29  # reset: first delay is 30 again, not the cap
        await delivery.reconcile()
        assert len(sender.sent) == 8
        clock[0] += 1
        await delivery.reconcile()
        assert sender.events()[-1] == "update" and len(sender.sent) == 9

    asyncio.run(scenario())


def test_failed_supersede_end_suppresses_the_replacement_start() -> None:
    async def scenario() -> None:
        delivery, sender, store, _ = make(["sent", "failed"])
        delivery.observe(candidate())
        await delivery.reconcile()
        store.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        delivery.observe(candidate("run-2", sequence=2))
        await delivery.reconcile()  # end fails: no start over it
        assert sender.events() == ["start", "end"] and store.rows
        await delivery.reconcile()  # end bypass succeeds, then start
        assert sender.events() == ["start", "end", "end", "start"]
        assert store.deleted == [(7, "run-1")] and store.rows == []

    asyncio.run(scenario())
