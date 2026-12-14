"""Task 244 regressions at the same API the native clients use."""

from contextlib import closing
from pathlib import Path

import pytest
from test_goals_schedules_api import goals_client

from maxd.settings import Settings
from maxd.store import connect, db, migrations


@pytest.mark.parametrize("prior", ["tracking", "active"])
def test_completion_remembers_prior_status_across_restart(tmp_path: Path, prior: str) -> None:
    with goals_client(tmp_path, "claude-subscription") as client:
        goal = client.post("/v1/goals", json={"title": "Plan", "category": "Life", "status": prior})
        url = f"/v1/goals/{goal.json()['id']}"
        assert client.patch(url, json={"status": "done"}).json()["previous_status"] == prior
        assert client.patch(url, json={"status": "done", "title": "New title"}).status_code == 200
    with goals_client(tmp_path, "claude-subscription") as client:
        completed = client.get(url).json()
        assert completed["status"] == "done"
        assert completed["previous_status"] == prior
        restored = client.patch(url, json={"status": completed["previous_status"]}).json()
        assert restored["status"] == prior
        assert restored["previous_status"] is None


def test_parent_validation_and_delete_are_atomic(tmp_path: Path) -> None:
    with goals_client(tmp_path, "claude-subscription") as client:
        spec = {"title": "Parent", "category": "Life"}
        assert client.post("/v1/goals", json=spec | {"parent_id": "missing"}).status_code == 422
        parent = client.post("/v1/goals", json=spec).json()
        child = client.post(
            "/v1/goals", json=spec | {"title": "Child", "parent_id": parent["id"]}
        ).json()
        grandchild = client.post(
            "/v1/goals", json=spec | {"title": "Grandchild", "parent_id": child["id"]}
        ).json()
        assert child["parent_id"] == parent["id"]
        assert grandchild["parent_id"] == child["id"]
        parent_url = f"/v1/goals/{parent['id']}"
        for invalid in ("missing", parent["id"], grandchild["id"]):
            rejected = client.patch(parent_url, json={"parent_id": invalid, "title": "Wrong"})
            assert rejected.status_code == 422
            assert rejected.json()["detail"][0]["loc"] == ["body", "parent_id"]
            assert client.get(parent_url).json() == parent
        assert client.delete(parent_url).status_code == 409
        assert len(client.get("/v1/goals").json()) == 3
        assert client.patch(f"/v1/goals/{child['id']}", json={"parent_id": None}).status_code == 200
        assert client.delete(parent_url).status_code == 204
        assert len(client.get("/v1/goals").json()) == 2


def test_upgrade_preserves_legacy_goal_and_schedule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = Settings(data_dir=tmp_path).database_path
    with closing(connect(path)) as connection, monkeypatch.context() as legacy:
        legacy.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:20])
        db.migrate(connection)
        with connection:
            _ = connection.execute(
                """INSERT INTO goals(id, title, category, status, progress_note, created_at)
                   VALUES ('legacy', 'Plan', 'Life', 'done', 'Finished', '2026-01-01T00:00:00Z')"""
            )
            _ = connection.execute(
                """INSERT INTO schedules (
                   id, goal_id, prompt, kind, cron, timezone, needs_desktop, approval_mode,
                   provider, enabled, created_at
                   ) VALUES (
                   'check', 'legacy', 'Review', 'cron', '0 9 * * *', 'Etc/UTC', 0,
                   'ask_risky', 'claude-subscription', 1, '2026-01-01T00:00:00Z')"""
            )

    with goals_client(tmp_path, "claude-subscription") as client:
        goal = client.get("/v1/goals/legacy").json()
        assert goal["status"] == "done"
        assert goal["progress_note"] == "Finished"
        assert goal["parent_id"] is None
        assert goal["previous_status"] is None
        schedule = client.get("/v1/schedules/check").json()
        assert schedule["goal_id"] == "legacy"
        assert schedule["enabled"] is True
        assert client.delete("/v1/goals/legacy").status_code == 409
