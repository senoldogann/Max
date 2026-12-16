from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.schedules.models import ScheduleSpec
from maxd.settings import ProviderName, Settings
from maxd.store import MIGRATIONS, DeviceTokenStore, connect
from maxd.store.goals import ScheduleStore
from maxd.store.migrations import known_count


def goals_client(tmp_path: Path, provider: ProviderName) -> httpx.Client:
    settings = Settings(data_dir=tmp_path, provider=provider)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    return cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    )


def test_goals_and_schedules_crud_and_unlink(tmp_path: Path) -> None:
    with goals_client(tmp_path, "claude-subscription") as client:
        goal = client.post("/v1/goals", json={"title": "Plan week", "category": "Life"})
        assert goal.status_code == 201
        key = cast(str, goal.json()["id"])
        goal_url = f"/v1/goals/{key}"
        updated = client.patch(goal_url, json={"status": "active", "progress_note": "Booked"})
        assert updated.json()["progress_note"] == "Booked"
        assert client.get("/v1/goals").json() == [updated.json()]
        assert client.get(goal_url).json()["status"] == "active"

        schedule = client.post(
            "/v1/schedules",
            json={
                "goal_id": key,
                "prompt": "Make a plan",
                "kind": "cron",
                "cron": "0 9 * * 1",
                "needs_desktop": True,
                "approval_mode": "ask_risky",
                "timezone": "Europe/Istanbul",
            },
        )
        assert schedule.status_code == 201
        assert schedule.json()["provider"] == "claude-subscription"
        assert schedule.json()["last_slot"] is None
        schedule_url = f"/v1/schedules/{schedule.json()['id']}"
        assert client.get(schedule_url).json() == schedule.json()
        assert client.get("/v1/schedules", params={"goal_id": key}).json() == [schedule.json()]
        assert client.delete(goal_url).status_code == 409
        changed = client.patch(
            schedule_url,
            json={
                "kind": "once",
                "cron": None,
                "run_at": "2099-12-31T12:00:00+02:00",
                "goal_id": None,
                "enabled": False,
            },
        )
        assert changed.status_code == 200
        assert changed.json()["run_at"] == "2099-12-31T10:00:00Z"
        assert changed.json()["enabled"] is False
        assert client.get("/v1/schedules", params={"goal_id": key}).json() == []
        assert client.delete(goal_url).status_code == 204
        assert client.get(goal_url).status_code == 404
        assert client.delete(schedule_url).status_code == 204
        assert client.get(schedule_url).status_code == 404


def test_scheduler_hold_defaults_off_sets_and_persists(tmp_path: Path) -> None:
    with goals_client(tmp_path, "claude-subscription") as client:
        held = client.get("/v1/schedules/hold")
        assert held.status_code == 200
        assert held.json() == {"paused": False, "updated_at": None}

        schedule = client.post(
            "/v1/schedules",
            json={"prompt": "Plan", "kind": "cron", "cron": "0 9 * * *"},
        )
        assert schedule.status_code == 201

        paused = client.put("/v1/schedules/hold", json={"paused": True})
        assert paused.status_code == 200
        assert paused.json()["paused"] is True
        assert paused.json()["updated_at"]
        assert client.get("/v1/schedules/hold").json() == paused.json()
        # The hold pauses starting, never the schedules themselves.
        [listed] = client.get("/v1/schedules").json()
        assert listed["enabled"] is True

        assert client.put("/v1/schedules/hold", json={"paused": "yes"}).status_code == 422
        assert client.put("/v1/schedules/hold", json={}).status_code == 422
        assert client.get("/v1/schedules/hold").json() == paused.json()

    # A fresh app on the same store still reads the hold: a restart must
    # not silently resume every schedule.
    with goals_client(tmp_path, "claude-subscription") as client:
        assert client.get("/v1/schedules/hold").json()["paused"] is True
        released = client.put("/v1/schedules/hold", json={"paused": False})
        assert released.json()["paused"] is False
        assert client.get("/v1/schedules/hold").json() == released.json()

    with goals_client(tmp_path, "claude-subscription") as client:
        client.headers.pop("Authorization")
        assert client.get("/v1/schedules/hold").status_code == 401
        assert client.put("/v1/schedules/hold", json={"paused": True}).status_code == 401


def test_schedule_errors_name_the_field_and_routes_require_auth(tmp_path: Path) -> None:
    with goals_client(tmp_path, "claude-subscription") as client:
        client.headers.pop("Authorization")
        for path in ("/v1/goals", "/v1/schedules"):
            for method in ("GET", "POST"):
                assert client.request(method, path).status_code == 401
            for method in ("GET", "PATCH", "DELETE"):
                assert client.request(method, f"{path}/example").status_code == 401
    with goals_client(tmp_path, "claude-subscription") as client:
        base = {"prompt": "Plan", "kind": "cron", "cron": "0 9 * * *"}
        for update, field in (
            ({"timezone": "Mars/Missing"}, "timezone"),
            ({"cron": "60 9 * * *"}, "cron"),
            ({"cron": None}, "cron"),
            ({"kind": "once", "cron": None, "run_at": "2099-12-31T09:00:00"}, "run_at"),
            ({"goal_id": "missing"}, "goal_id"),
        ):
            response = client.post("/v1/schedules", json=base | update)
            assert response.status_code == 422, response.text
            assert response.json()["detail"][0]["loc"] == ["body", field]
        assert client.get("/v1/schedules").json() == []


def test_patch_once_schedule_run_at_stores_utc_and_rejects_invalid(tmp_path: Path) -> None:
    with goals_client(tmp_path, "claude-subscription") as client:
        goal = client.post("/v1/goals", json={"title": "Plan week", "category": "Life"})
        key = cast(str, goal.json()["id"])
        schedule = client.post(
            "/v1/schedules",
            json={
                "goal_id": key,
                "prompt": "Call",
                "kind": "once",
                "run_at": "2099-12-31T12:00:00+02:00",
            },
        )
        assert schedule.status_code == 201
        url = f"/v1/schedules/{schedule.json()['id']}"
        changed = client.patch(url, json={"run_at": "2099-01-15T12:30:00+02:00"})
        assert changed.status_code == 200, changed.text
        assert changed.json()["run_at"] == "2099-01-15T10:30:00Z"
        assert client.get(url).json()["run_at"] == "2099-01-15T10:30:00Z"
        for invalid in ("tomorrow", 123):
            response = client.patch(url, json={"run_at": invalid})
            assert response.status_code == 422, response.text
            assert response.json()["detail"][0]["loc"] == ["body", "run_at"]
        assert client.get(url).json()["run_at"] == "2099-01-15T10:30:00Z"


def test_once_run_at_must_be_in_the_future_but_pausing_an_old_one_works(
    tmp_path: Path,
) -> None:
    with goals_client(tmp_path, "claude-subscription") as client:
        past = client.post(
            "/v1/schedules",
            json={"prompt": "Call", "kind": "once", "run_at": "2020-01-01T09:00:00Z"},
        )
        assert past.status_code == 422, past.text
        assert past.json()["detail"][0]["loc"] == ["body", "run_at"]
        assert past.json()["detail"][0]["msg"] == "Pick a time in the future."
        future = client.post(
            "/v1/schedules",
            json={"prompt": "Call", "kind": "once", "run_at": "2099-01-15T09:00:00Z"},
        )
        assert future.status_code == 201, future.text
        url = f"/v1/schedules/{future.json()['id']}"
        refused = client.patch(url, json={"run_at": "2020-01-01T09:00:00Z"})
        assert refused.status_code == 422, refused.text
        assert refused.json()["detail"][0]["msg"] == "Pick a time in the future."

        # An old one-off, seeded before its time, can still be paused; only
        # a patch that sets run_at or kind=once revalidates the time.
        old = ScheduleStore(Settings(data_dir=tmp_path).database_path).create(
            ScheduleSpec(
                prompt="Old",
                kind="once",
                run_at=datetime(2020, 1, 1, 9, 0, tzinfo=UTC),
                enabled=False,
            ),
            datetime(2019, 1, 1, tzinfo=UTC),
        )
        old_url = f"/v1/schedules/{old.id}"
        assert client.patch(old_url, json={"kind": "once"}).status_code == 422
        paused = client.patch(old_url, json={"enabled": False})
        assert paused.status_code == 200, paused.text
        assert paused.json()["enabled"] is False


def test_v2_store_upgrades_without_losing_existing_data(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    with closing(connect(settings.database_path)) as db, db:
        db.executescript(";\n".join(MIGRATIONS[:2]))
        db.execute("PRAGMA user_version = 2")
        db.execute("INSERT INTO conversations VALUES ('older', 'Old chat', '2026-12-01')")
        db.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('m1', 'older', 'user', 'Old chat', '2026-12-01')"
        )
    for _ in range(2):
        with goals_client(tmp_path, "claude-subscription") as client:
            assert client.get("/v1/goals").json() == []
            assert client.get("/v1/conversations").json()[0]["id"] == "older"
    with closing(connect(settings.database_path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (known_count(),)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_schedules_run_on_the_configured_provider(tmp_path: Path) -> None:
    with goals_client(tmp_path, "opencode-go") as client:
        # A body that omits the provider gets the configured one.
        created = client.post(
            "/v1/schedules",
            json={"prompt": "Plan", "kind": "cron", "cron": "0 9 * * *"},
        )
        assert created.status_code == 201, created.text
        assert created.json()["provider"] == "opencode-go"
        assert created.json()["approval_mode"] == "ask_risky"
        assert created.json()["blocked"] is None
        url = f"/v1/schedules/{created.json()['id']}"

        # A body that names another provider is refused, on create and patch.
        for provider in ("claude-api", "claude-subscription"):
            refused = client.post(
                "/v1/schedules",
                json={
                    "prompt": "Plan",
                    "kind": "cron",
                    "cron": "0 9 * * *",
                    "provider": provider,
                },
            )
            assert refused.status_code == 422, refused.text
            assert refused.json()["detail"][0]["loc"] == ["body", "provider"]
            assert "opencode-go" in refused.json()["detail"][0]["msg"]
            patched = client.patch(url, json={"provider": provider})
            assert patched.status_code == 422, patched.text
            assert patched.json()["detail"][0]["loc"] == ["body", "provider"]
        assert [row["id"] for row in client.get("/v1/schedules").json()] == [created.json()["id"]]
        assert client.get(url).json()["provider"] == "opencode-go"

        # A stored schedule on another provider lists why it cannot run,
        # can still be paused, and unblocks when its provider is fixed.
        stored = ScheduleStore(Settings(data_dir=tmp_path).database_path).create(
            ScheduleSpec(
                prompt="Old",
                kind="cron",
                cron="0 9 * * *",
                provider="claude-api",
            ),
            datetime(2026, 12, 10, tzinfo=UTC),
        )
        stored_url = f"/v1/schedules/{stored.id}"
        reason = {
            "kind": "provider_mismatch",
            "provider": "claude-api",
            "configured_provider": "opencode-go",
        }
        assert client.get(stored_url).json()["blocked"] == reason
        listed = {row["id"]: row for row in client.get("/v1/schedules").json()}
        assert listed[stored.id]["blocked"] == reason
        paused = client.patch(stored_url, json={"enabled": False})
        assert paused.status_code == 200, paused.text
        assert paused.json()["blocked"] == reason
        fixed = client.patch(stored_url, json={"provider": "opencode-go"})
        assert fixed.status_code == 200, fixed.text
        assert fixed.json()["blocked"] is None


def test_a_schedule_without_a_zone_is_saved_in_the_owner_zone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Europe/Istanbul")
    body = {"prompt": "Plan the day", "kind": "cron", "cron": "0 8 * * *"}
    with goals_client(tmp_path, "claude-subscription") as client:
        implied = client.post("/v1/schedules", json=body)
        assert implied.status_code == 201, implied.text
        assert implied.json()["timezone"] == "Europe/Istanbul"
        named = client.post("/v1/schedules", json={**body, "timezone": "Etc/UTC"})
        assert named.status_code == 201, named.text
        assert named.json()["timezone"] == "Etc/UTC"

        monkeypatch.setenv("TZ", "Mars/Olympus")
        unreadable = client.post("/v1/schedules", json=body)
        assert unreadable.status_code == 503
        assert "Mars/Olympus" in unreadable.json()["detail"]
        assert client.post("/v1/schedules", json={**body, "timezone": "Etc/UTC"}).status_code == 201


def test_a_too_frequent_cron_and_a_twenty_first_enabled_schedule_are_refused(
    tmp_path: Path,
) -> None:
    with goals_client(tmp_path, "claude-subscription") as client:
        frequent = client.post(
            "/v1/schedules",
            json={"prompt": "Plan", "kind": "cron", "cron": "* * * * *"},
        )
        assert frequent.status_code == 422, frequent.text
        assert frequent.json()["detail"][0]["type"] == "cron_too_frequent"
        assert frequent.json()["detail"][0]["loc"] == ["body", "cron"]

        for index in range(20):
            created = client.post(
                "/v1/schedules",
                json={"prompt": f"Plan {index}", "kind": "cron", "cron": "0 9 * * *"},
            )
            assert created.status_code == 201, created.text
            assert created.json()["consecutive_failures"] == 0
        refused = client.post(
            "/v1/schedules",
            json={"prompt": "One too many", "kind": "cron", "cron": "0 9 * * *"},
        )
        assert refused.status_code == 422, refused.text
        assert refused.json()["detail"][0]["type"] == "too_many_enabled_schedules"
        assert refused.json()["detail"][0]["loc"] == ["body", "enabled"]

        # A paused schedule still saves, but switching it on is refused
        # until one of the twenty is turned off.
        paused = client.post(
            "/v1/schedules",
            json={
                "prompt": "Waiting",
                "kind": "cron",
                "cron": "0 9 * * *",
                "enabled": False,
            },
        )
        assert paused.status_code == 201, paused.text
        paused_url = f"/v1/schedules/{paused.json()['id']}"
        switched = client.patch(paused_url, json={"enabled": True})
        assert switched.status_code == 422, switched.text
        assert switched.json()["detail"][0]["type"] == "too_many_enabled_schedules"
        first = client.get("/v1/schedules").json()[-1]
        assert (
            client.patch(f"/v1/schedules/{first['id']}", json={"enabled": False}).status_code == 200
        )
        assert client.patch(paused_url, json={"enabled": True}).status_code == 200
