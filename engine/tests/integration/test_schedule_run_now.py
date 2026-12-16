"""Run now starts one schedule once, and its run history lists runs newest first."""

import time
from contextlib import closing
from pathlib import Path
from typing import cast

from maxd.store import RunStore, connect
from support.hook_fixture import HookFixture, hook_fixture, wait_done
from support.scheduler_fixture import run_ids
from support.waits import HANG_GUARD_SECONDS


def _run_now(fixture: HookFixture) -> str:
    response = fixture.client.post(f"/v1/schedules/{fixture.schedule_id}/run")
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["schedule_id"] == fixture.schedule_id
    assert body["state"] == "started", body
    return cast(str, body["run_id"])


def _wait_runs(fixture: HookFixture, count: int) -> list[str]:
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while len(run_ids(fixture.settings)) < count and time.monotonic() < deadline:
        time.sleep(0.01)
    return run_ids(fixture.settings)


def test_run_now_starts_one_run_in_the_home_chat_and_keeps_the_schedule_timing(
    tmp_path: Path,
) -> None:
    with hook_fixture(tmp_path) as fixture:
        schedule = fixture.client.get(f"/v1/schedules/{fixture.schedule_id}").json()
        run_id = _run_now(fixture)
        assert run_id in _wait_runs(fixture, 1)
        wait_done(fixture, run_id)
        run = RunStore(fixture.settings.database_path).get_run(run_id)
        assert run is not None
        assert run.schedule_id == fixture.schedule_id
        assert run.conversation_id == schedule["conversation_id"]
        assert run.approval_mode == "ask_risky"
        after = fixture.client.get(f"/v1/schedules/{fixture.schedule_id}").json()
        assert after["last_slot"] == schedule["last_slot"]
        assert after["enabled"] is True
        with closing(connect(fixture.settings.database_path)) as db:
            kind = db.execute(
                "SELECT kind FROM messages WHERE run_id = ? AND role = 'user'", (run_id,)
            ).fetchone()
        assert kind == ("scheduled_event",)


def test_run_now_history_is_newest_first_bounded_and_for_one_schedule(
    tmp_path: Path,
) -> None:
    with hook_fixture(tmp_path) as fixture:
        schedule = fixture.client.get(f"/v1/schedules/{fixture.schedule_id}").json()
        home = schedule["conversation_id"]
        with closing(connect(fixture.settings.database_path)) as db, db:
            for index, created in enumerate(
                ("2026-12-01T09:00:00+00:00", "2026-12-02T09:00:00+00:00")
            ):
                db.execute(
                    "INSERT INTO runs (id, conversation_id, status, created_at, finished_at,"
                    " schedule_id) VALUES (?, ?, 'done', ?, ?, ?)",
                    (f"run-{index}", home, created, created, fixture.schedule_id),
                )
            db.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at)"
                " VALUES ('other', ?, 'done', '2026-12-03T09:00:00+00:00')",
                (home,),
            )
        url = f"/v1/schedules/{fixture.schedule_id}/runs"
        response = fixture.client.get(url)
        assert response.status_code == 200, response.text
        rows = response.json()
        assert [row["id"] for row in rows] == ["run-1", "run-0"]
        assert rows[0]["status"] == "done"
        assert rows[0]["finished_at"] == "2026-12-02T09:00:00+00:00"
        limited = fixture.client.get(url, params={"limit": 1})
        assert [row["id"] for row in limited.json()] == ["run-1"]
        assert fixture.client.get(url, params={"limit": 0}).status_code == 422
        assert fixture.client.get(url, params={"limit": 101}).status_code == 422
        assert fixture.client.get(f"/v1/schedules/{'0' * 32}/runs").status_code == 404


def test_run_now_is_refused_while_held_switched_off_or_unknown(tmp_path: Path) -> None:
    with hook_fixture(tmp_path) as fixture:
        hold = "/v1/schedules/hold"
        assert fixture.client.put(hold, json={"paused": True}).status_code == 200
        held = fixture.client.post(f"/v1/schedules/{fixture.schedule_id}/run")
        assert held.status_code == 409
        assert held.json()["detail"]["code"] == "scheduler_held"
        assert fixture.client.put(hold, json={"paused": False}).status_code == 200
        off = fixture.client.patch(f"/v1/schedules/{fixture.schedule_id}", json={"enabled": False})
        assert off.status_code == 200, off.text
        refused = fixture.client.post(f"/v1/schedules/{fixture.schedule_id}/run")
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "schedule_disabled"
        unknown = fixture.client.post(f"/v1/schedules/{'0' * 32}/run")
        assert unknown.status_code == 404
        assert run_ids(fixture.settings) == []
