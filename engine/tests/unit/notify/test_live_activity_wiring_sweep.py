"""Sweep/tick wiring tests (task 617 layer 8).

Split from test_live_activity_wiring.py so layer 7 stays within the
400-line cap; no assertion dropped.
"""

import asyncio

from test_live_activity_wiring import NOW, make, spawn

from maxd.providers.base import Error
from maxd.store.live_activity_tokens import LiveActivityRow


def test_startup_sweep_ends_leftovers_and_retries_failed_end() -> None:
    async def scenario() -> None:
        wiring, sender, store, runs, _ = make(["failed"])
        spawn(wiring, runs, "run-live")  # a spawn beating the sweep owns its row
        runs.add("run-done", "done", ["tool_step", "done"])
        runs.add("run-stopped", "error", ["error"])
        runs.errors["run-stopped"] = Error("interrupted", "owner stop")
        runs.add("run-flight", "running")
        store.inactive = {10}
        rows = [
            (7, "run-done", "tok-done"),
            (8, "run-stopped", "tok-stopped"),
            (9, "run-flight", "tok-flight"),
            (10, "run-gone", "tok-inactive"),
            (11, "run-live", "tok-live"),
            (12, "run-gone", "tok-gone"),
        ]
        store.rows = [LiveActivityRow(d, r, t, "sandbox") for d, r, t in rows]
        await wiring.startup_sweep()
        sent = {token: aps for token, aps in sender.sent}
        assert set(sent) == {"tok-done", "tok-stopped", "tok-flight", "tok-gone"}
        assert sent["tok-done"]["dismissal-date"] == NOW + 900
        assert sent["tok-stopped"]["content-state"] == {"phase": "stopped", "stepCount": 0}
        assert sent["tok-stopped"]["dismissal-date"] == NOW + 900
        assert sent["tok-flight"]["dismissal-date"] == sent["tok-gone"]["dismissal-date"] == NOW
        # Failed done-end kept for retry; inactive pruned unsent; live row kept.
        assert {(r.device_id, r.run_id) for r in store.rows} == {(7, "run-done"), (11, "run-live")}
        await wiring.pump()  # tick retry (one end bypass per failure streak)
        assert sender.sent[-1][0] == "tok-done"
        assert {(r.device_id, r.run_id) for r in store.rows} == {(11, "run-live")}

    asyncio.run(scenario())


def test_tick_pumps_store_errors_never_raise_and_close_is_safe() -> None:
    async def scenario() -> None:
        sleeps: list[float] = []

        async def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            await asyncio.sleep(0)
            if len(sleeps) > 1:
                raise asyncio.CancelledError

        wiring, sender, store, runs, _ = make(sleep=sleep)
        await wiring.close()  # never started: no-op
        spawn(wiring, runs, "run-1")
        store.rows_fail = True
        await wiring.pump()  # store down: logged, nothing sent, no raise
        assert sender.sent == []
        store.rows_fail = False
        wiring.start_tick()
        wiring.start_tick()  # idempotent
        for _ in range(20):
            await asyncio.sleep(0)
        await wiring.close()
        assert sleeps == [5, 5] and sender.events() == ["start"]

    asyncio.run(scenario())
