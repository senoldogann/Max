"""Review-fix tests for Live Activity delivery (task 617 layer 6).

Supersede and unregistered handling, plus the independent-review
fixes: observe/reconcile race (snapshot desired, compare-and-clear
prune) and delete-failure orphan rows.
"""

import asyncio
from typing import cast

from test_live_activity_delivery import candidate, make

from maxd.json_types import JsonValue
from maxd.notify.live_activity import LiveActivityState
from maxd.store.live_activity_tokens import LiveActivityRow, LiveActivityTarget


def test_supersede_ends_silently_then_starts_the_newest() -> None:
    async def scenario() -> None:
        delivery, sender, store, clock = make()
        delivery.observe(candidate())
        await delivery.reconcile()
        store.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        clock[0] += 5
        assert not delivery.observe(candidate("run-old", sequence=0))
        delivery.observe(candidate("run-2", sequence=2))
        await delivery.reconcile()
        assert sender.events() == ["start", "end", "start"]
        end = sender.sent[1][1]
        state = cast("dict[str, JsonValue]", end["content-state"])
        assert state["phase"] == "stopped" and end["dismissal-date"] == clock[0]
        assert store.deleted == [(7, "run-1")]

    asyncio.run(scenario())


def test_unregistered_forgets_the_right_token() -> None:
    async def scenario() -> None:
        delivery, _sender, store, _ = make(["unregistered"])
        delivery.observe(candidate())
        await delivery.reconcile()
        assert store.forgotten == ["start-token"] and store.starts == []
        delivery2, sender2, store2, clock2 = make(["sent", "unregistered"])
        delivery2.observe(candidate())
        await delivery2.reconcile()
        store2.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        clock2[0] += 5
        delivery2.observe(candidate(state=LiveActivityState("asking", 1, "secret")))
        await delivery2.reconcile()
        assert sender2.events() == ["start", "update"]
        assert store2.deleted == [(7, "run-1")]
        await delivery2.reconcile()  # never re-start the unreachable activity
        assert sender2.events() == ["start", "update"]

    asyncio.run(scenario())


def test_observe_none_only_clears_the_pruned_run() -> None:
    async def scenario() -> None:
        delivery, sender, _, _ = make()
        delivery.observe(candidate())
        delivery.observe(candidate("run-2", sequence=2))
        assert not delivery.observe(None, pruned_run_id="run-1")  # stale prune
        assert not delivery.observe(None)  # no id, no clear
        await delivery.reconcile()
        assert sender.events() == ["start"]
        assert sender.sent[0][1]["attributes"] == {"runID": "run-2", "conversationID": "chat-run-2"}
        delivery2, sender2, _, _ = make()
        delivery2.observe(candidate())
        assert delivery2.observe(None, pruned_run_id="run-1")
        await delivery2.reconcile()
        assert sender2.sent == [] and not delivery2.active

    asyncio.run(scenario())


def test_mid_await_observe_cannot_mix_or_crash_the_start() -> None:
    async def scenario() -> None:
        # Prune lands during the supersede end: the snapshot start
        # still goes out for run-2 with run-2's conversation.
        delivery, sender, store, _ = make()
        delivery.observe(candidate())
        await delivery.reconcile()
        store.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        delivery.observe(candidate("run-2", sequence=2))
        observed: list[bool] = []

        def prune(aps: dict[str, JsonValue]) -> None:
            if aps["event"] == "end":
                observed.append(delivery.observe(None, pruned_run_id="run-2"))

        sender.hook = prune
        await delivery.reconcile()
        assert observed == [True] and sender.events() == ["start", "end", "start"]
        assert sender.sent[-1][1]["attributes"] == {
            "runID": "run-2",
            "conversationID": "chat-run-2",
        }
        sender.hook = None
        await delivery.reconcile()  # desired pruned: forget the started run
        assert store.deleted == [(7, "run-1"), (7, "run-2")] and not delivery.active
        # A newer run lands during the end: no runID/conversation mix.
        delivery2, sender2, store2, _ = make()
        delivery2.observe(candidate())
        await delivery2.reconcile()
        store2.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        delivery2.observe(candidate("run-2", sequence=2))

        def newer(aps: dict[str, JsonValue]) -> None:
            if aps["event"] == "end":
                delivery2.observe(candidate("run-3", sequence=3))

        sender2.hook = newer
        await delivery2.reconcile()
        assert sender2.events() == ["start", "end", "start"]
        assert sender2.sent[-1][1]["attributes"] == {
            "runID": "run-2",
            "conversationID": "chat-run-2",
        }
        sender2.hook = None
        await delivery2.reconcile()  # now run-3 supersedes, its own conversation
        assert sender2.events() == ["start", "end", "start", "start"]
        assert sender2.sent[-1][1]["attributes"] == {
            "runID": "run-3",
            "conversationID": "chat-run-3",
        }

    asyncio.run(scenario())


def test_one_reconcile_snapshots_desired_for_every_device() -> None:
    async def scenario() -> None:
        delivery, sender, store, _ = make()
        store.starts.append(LiveActivityTarget(8, "start-token-8", "production"))
        delivery.observe(candidate())

        def newer(aps: dict[str, JsonValue]) -> None:
            if aps["event"] == "start":
                delivery.observe(candidate("run-2", sequence=2))

        sender.hook = newer
        await delivery.reconcile()  # both devices start the snapshot run
        assert sender.events() == ["start", "start"]
        assert [aps["attributes"] for _, aps in sender.sent] == [
            {"runID": "run-1", "conversationID": "chat-run-1"}
        ] * 2
        assert [(t, e) for t, e, _, _ in sender.calls] == [
            ("start-token", "sandbox"),
            ("start-token-8", "production"),
        ]
        sender.hook = None
        await delivery.reconcile()  # next pass moves both to run-2
        assert sender.events() == ["start"] * 4
        assert store.deleted == [(7, "run-1"), (8, "run-1")]

    asyncio.run(scenario())


def test_forget_delete_failure_suppresses_start_and_retries() -> None:
    async def scenario() -> None:
        delivery, sender, store, _ = make()
        delivery.observe(candidate())
        await delivery.reconcile()
        store.delete_failures = 1
        delivery.observe(candidate("run-2", sequence=2))
        await delivery.reconcile()  # forget (no update row) delete raises
        assert sender.events() == ["start"] and store.deleted == []
        await delivery.reconcile()  # retry deletes, then the start goes out
        assert sender.events() == ["start", "start"]
        assert store.deleted == [(7, "run-1")] and store.delete_attempts == 2
        assert sender.sent[-1][1]["attributes"] == {
            "runID": "run-2",
            "conversationID": "chat-run-2",
        }

    asyncio.run(scenario())


def test_end_delete_failure_suppresses_start_and_retries() -> None:
    async def scenario() -> None:
        delivery, sender, store, _ = make()
        delivery.observe(candidate())
        await delivery.reconcile()
        store.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        store.delete_failures = 1
        delivery.observe(candidate("run-2", sequence=2))
        await delivery.reconcile()  # end accepted, row delete raises
        assert sender.events() == ["start", "end"] and store.rows and store.deleted == []
        await delivery.reconcile()  # forget retries the delete, then start
        assert sender.events() == ["start", "end", "start"]
        assert store.deleted == [(7, "run-1")] and store.rows == []
        assert store.delete_attempts == 2

    asyncio.run(scenario())


def test_unregistered_update_delete_failure_retries_without_resending() -> None:
    async def scenario() -> None:
        delivery, sender, store, _ = make(["sent", "unregistered"])
        delivery.observe(candidate())
        await delivery.reconcile()
        store.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        store.delete_failures = 1
        delivery.observe(candidate(state=LiveActivityState("asking", 1, "approval")))
        await delivery.reconcile()
        assert sender.events() == ["start", "update"] and store.rows and store.deleted == []
        await delivery.reconcile()  # forget only: no re-send to the dead token
        assert sender.events() == ["start", "update"]
        assert store.deleted == [(7, "run-1")] and store.rows == []
        await delivery.reconcile()  # gone guard: never re-start it either
        assert sender.events() == ["start", "update"] and store.delete_attempts == 2

    asyncio.run(scenario())


def test_unregistered_end_delete_failure_retries_before_replacement() -> None:
    async def scenario() -> None:
        delivery, sender, store, _ = make(["sent", "unregistered"])
        delivery.observe(candidate())
        await delivery.reconcile()
        store.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        store.delete_failures = 1
        delivery.observe(candidate(state=LiveActivityState("done", 1)))
        await delivery.reconcile()
        assert sender.events() == ["start", "end"] and store.rows and store.deleted == []
        delivery.observe(candidate("run-2", sequence=2))
        await delivery.reconcile()  # delete retries first, then the start
        assert sender.events() == ["start", "end", "start"]
        assert store.deleted == [(7, "run-1")] and store.rows == []
        # Same inside a supersede sequence: no start over the held record.
        delivery2, sender2, store2, _ = make(["sent", "unregistered"])
        delivery2.observe(candidate())
        await delivery2.reconcile()
        store2.rows.append(LiveActivityRow(7, "run-1", "update-run-1", "sandbox"))
        store2.delete_failures = 1
        delivery2.observe(candidate("run-2", sequence=2))
        await delivery2.reconcile()
        assert sender2.events() == ["start", "end"] and store2.rows
        await delivery2.reconcile()
        assert sender2.events() == ["start", "end", "start"]
        assert store2.deleted == [(7, "run-1")] and store2.rows == []

    asyncio.run(scenario())
