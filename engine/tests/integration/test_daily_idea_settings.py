"""Task 211: a live Ideas-only setting on both protected listeners."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.ideas.delivery import IdeaDelivery
from maxd.ideas.models import ScheduleIdea
from maxd.ideas.push_settings import IdeaPushSettings
from maxd.ideas.store import IdeaStore
from maxd.settings import Settings
from maxd.store import DeviceTokenStore


def test_daily_idea_setting_is_device_authenticated_and_live(tmp_path: Path) -> None:
    """Task 211: toggle the Ideas preference without restarting the engine."""
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    route = "/v1/settings/daily-ideas"
    with TestClient(app, headers={"X-Max-API": "3"}) as client:
        assert client.get(route).status_code == 401
        assert client.put(route, json={"enabled": True}).status_code == 401
        headers = {"Authorization": f"Bearer {token}"}
        assert (
            "daily_idea_notifications"
            in client.get("/v1/version", headers=headers).json()["features"]
        )
        assert client.get(route, headers=headers).json() == {"enabled": False}
        assert client.put(route, json={"enabled": "yes"}, headers=headers).status_code == 422
        assert client.put(route, json={"enabled": True}, headers=headers).status_code == 204
        assert client.get(route, headers=headers).json() == {"enabled": True}
        assert client.put(route, json={"enabled": False}, headers=headers).status_code == 204
        assert client.get(route, headers=headers).json() == {"enabled": False}


@pytest.mark.parametrize(("action", "status"), [("accept", 200), ("dismiss", 204)])
def test_a_successful_idea_response_rearms_daily_notifications(
    tmp_path: Path, action: str, status: int
) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    delivery = IdeaDelivery(settings.database_path)
    now = datetime.now(UTC)
    first = (now - timedelta(days=15)).replace(hour=10)
    ideas = IdeaStore(tmp_path / "ideas.json")
    spec = ScheduleIdea(
        kind="schedule", title="Daily fixture", why="Test", prompt="Test", cron="0 9 * * *"
    )
    assert ideas.add_daily([spec], first, "Etc/UTC", None, delivery.stage)
    claim = delivery.claim(ideas, first, "Etc/UTC", True)
    assert claim is not None
    delivery.record(claim, "accepted", 200, first)
    prefs = IdeaPushSettings(settings.database_path)
    assert prefs.paused(now, "Etc/UTC")

    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    with TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}) as client:
        assert client.post(f"/v1/ideas/missing/{action}").status_code == 404
        assert prefs.paused(now, "Etc/UTC")
        assert client.post(f"/v1/ideas/{claim}/{action}").status_code == status
    assert not prefs.paused(now, "Etc/UTC")
