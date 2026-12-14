"""The gates a signed hook call passes before it runs: the scheduler
hold, stop everything, a schedule switched off while a call waits, the
rejected-attempt budget, and the approval mode a hook run gets.

Found in review-511-r1 (findings 1, 3 and 4): none of these had a
test, a Full Auto schedule's hook ran in Full Auto, and an unknown
schedule id answered differently from a real one under a flood."""

import time
from contextlib import closing
from pathlib import Path
from typing import cast

from maxd.store import RunStore, connect
from support.hook_fixture import HookFixture, call_hook, hook_fixture, wait_done
from support.scheduler_fixture import run_ids
from support.waits import HANG_GUARD_SECONDS

UNKNOWN_ID = "0" * 32


def _hold(fixture: HookFixture, paused: bool) -> None:
    response = fixture.client.put("/v1/schedules/hold", json={"paused": paused})
    assert response.status_code == 200, response.text


def _queued(fixture: HookFixture, payload: bytes) -> None:
    response = call_hook(fixture, payload)
    assert response.status_code == 202, response.text
    assert response.json()["state"] == "queued"
    assert response.json()["run_id"] is None


def _wait_runs(fixture: HookFixture, count: int) -> list[str]:
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while len(run_ids(fixture.settings)) < count and time.monotonic() < deadline:
        time.sleep(0.01)
    return run_ids(fixture.settings)


def test_full_auto_schedule_hook_runs_in_ask_risky(tmp_path: Path) -> None:
    """review-511-r1 finding 1: the payload is untrusted and taint has
    not landed, so a hook run never gets Full Auto."""
    with hook_fixture(tmp_path) as fixture:
        with closing(connect(fixture.settings.database_path)) as db, db:
            db.execute(
                "UPDATE schedules SET approval_mode='full_auto' WHERE id=?",
                (fixture.schedule_id,),
            )
        response = call_hook(fixture, b"CI failed")
        assert response.status_code == 202, response.text
        run_id = cast(str, response.json()["run_id"])
        wait_done(fixture, run_id)
        run = RunStore(fixture.settings.database_path).get_run(run_id)
        assert run is not None
        assert run.approval_mode == "ask_risky"
        with closing(connect(fixture.settings.database_path)) as db:
            row = db.execute(
                "SELECT approval_mode FROM conversations WHERE id=?", (run.conversation_id,)
            ).fetchone()
        assert row[0] == "ask_risky"


def test_hook_under_the_hold_answers_queued_and_starts_on_release(tmp_path: Path) -> None:
    """review-511-r1 finding 3."""
    with hook_fixture(tmp_path) as fixture:
        _hold(fixture, True)
        _queued(fixture, b"event during the hold")
        assert run_ids(fixture.settings) == []
        _hold(fixture, False)
        started = _wait_runs(fixture, 1)
        assert len(started) == 1
        wait_done(fixture, started[0])


def test_stop_everything_drops_a_waiting_hook_call(tmp_path: Path) -> None:
    """review-511-r1 finding 3."""
    with hook_fixture(tmp_path) as fixture:
        _hold(fixture, True)
        _queued(fixture, b"event before stop everything")
        stopped = fixture.client.post("/v1/runs/stop")
        assert stopped.status_code == 200, stopped.text
        _hold(fixture, False)
        assert run_ids(fixture.settings) == []


def test_a_waiting_hook_call_is_dropped_when_its_schedule_is_switched_off(
    tmp_path: Path,
) -> None:
    """review-511-r1 finding 3."""
    with hook_fixture(tmp_path) as fixture:
        _hold(fixture, True)
        _queued(fixture, b"event before the switch-off")
        url = f"/v1/schedules/{fixture.schedule_id}"
        assert fixture.client.patch(url, json={"enabled": False}).status_code == 200
        _hold(fixture, False)
        assert run_ids(fixture.settings) == []


def test_unknown_id_answers_the_same_401_as_a_bad_signature(tmp_path: Path) -> None:
    """review-511-r1 findings 3 and 4."""
    with hook_fixture(tmp_path) as fixture:
        bad = call_hook(fixture, b"x", secret="wrong-secret")
        unknown = call_hook(fixture, b"x", schedule_id=UNKNOWN_ID)
        assert bad.status_code == unknown.status_code == 401
        assert bad.json() == unknown.json()
        assert bad.headers.get("retry-after") == unknown.headers.get("retry-after")


def test_too_many_rejected_attempts_answer_429_before_reading_the_secret(
    tmp_path: Path,
) -> None:
    """review-511-r1 finding 3."""
    with hook_fixture(tmp_path) as fixture:
        rejected = [call_hook(fixture, b"x", secret="wrong-secret") for _ in range(60)]
        assert {response.status_code for response in rejected} == {401}
        reads = fixture.secrets.reads
        limited = call_hook(fixture, b"x", secret="wrong-secret")
        assert limited.status_code == 429
        assert int(limited.headers["retry-after"]) >= 1
        assert fixture.secrets.reads == reads
        # The budget also stops the real caller for the rest of the
        # minute (the documented trade-off).
        assert call_hook(fixture, b"real event").status_code == 429


def test_an_unknown_id_is_rate_limited_like_a_real_one(tmp_path: Path) -> None:
    """review-511-r1 finding 4: a flood on an unknown id answered 401
    forever while a real id turned to 429, so the 61st answer told
    them apart."""
    with hook_fixture(tmp_path) as fixture:
        real = [call_hook(fixture, b"x", secret="wrong-secret") for _ in range(61)]
        unknown = [
            call_hook(fixture, b"x", secret="wrong-secret", schedule_id=UNKNOWN_ID)
            for _ in range(61)
        ]
        assert [r.status_code for r in real] == [r.status_code for r in unknown]
        assert real[-1].status_code == 429
        assert real[-1].json() == unknown[-1].json()
        assert fixture.secrets.reads == 60
