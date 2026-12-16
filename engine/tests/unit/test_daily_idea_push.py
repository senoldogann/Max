"""Task 211: daily Ideas use the strict sender without leaking idea content."""

import asyncio
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.ideas.daily_push import DailyIdeaPush
from maxd.ideas.delivery import IdeaDelivery, Outcome
from maxd.ideas.models import ChatIdea, IdeaSpec
from maxd.ideas.push_settings import IdeaPushSettings
from maxd.ideas.store import IdeaStore
from maxd.json_types import JsonObject
from maxd.notify.sender import PushOptions
from maxd.settings import PushEnvironment
from maxd.store import DeviceTokenStore
from maxd.store.tokens import PushTarget


class _Sender:
    def __init__(self) -> None:
        self.attempts: list[JsonObject] = []

    async def send_strict(
        self,
        device_token: str,
        environment: PushEnvironment,
        options: PushOptions,
        payload: JsonObject,
    ) -> tuple[Outcome, int | None]:
        assert device_token == "synthetic" and environment == "sandbox"
        assert options.expiration == 0
        self.attempts.append(payload)
        return "unknown", None


@pytest.mark.parametrize("withheld", [None, "disabled", "dismissed", "paused", "stopped"])
def test_quiet_then_single_generic_attempt_after_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, withheld: str | None
) -> None:
    db = tmp_path / "max.sqlite3"
    devices = DeviceTokenStore(db)
    devices.initialize()

    def targets(_store: DeviceTokenStore) -> list[PushTarget]:
        return [PushTarget("synthetic", "sandbox")]

    monkeypatch.setattr(DeviceTokenStore, "push_targets", targets)
    store = IdeaStore(tmp_path / "ideas.json")
    ledger = IdeaDelivery(db)
    prefs = IdeaPushSettings(db)
    now = datetime(2026, 12, 15, 22, tzinfo=UTC)
    sender = _Sender()
    running = True

    def clock() -> datetime:
        return now

    def allow() -> bool:
        return running

    push = DailyIdeaPush(store, ledger, prefs, devices, sender, clock, lambda: "Etc/UTC", allow)
    prefs.set_enabled(True, now)
    batch: list[IdeaSpec] = [
        ChatIdea(kind="chat", title="Private subject", why="Private why", prompt="Private prompt")
    ]
    assert store.add_daily(batch, now, "Etc/UTC", None, push.stage)
    asyncio.run(push.deliver())
    assert sender.attempts == []
    now += timedelta(hours=11)
    if withheld == "disabled":
        prefs.set_enabled(False, now)
    if withheld == "dismissed":
        assert store.dismiss(store.list_open()[0].id) is not None
    if withheld == "paused":
        # A previous accepted alert on another day started the unanswered window.
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute(
                "UPDATE idea_push_settings SET unanswered_at=?",
                ((now - timedelta(days=14)).isoformat(),),
            )
    if withheld == "stopped":
        running = False
    asyncio.run(push.deliver())
    restarted = DailyIdeaPush(
        store, ledger, prefs, devices, sender, clock, lambda: "Etc/UTC", allow
    )
    asyncio.run(restarted.deliver())
    if withheld is not None:
        assert sender.attempts == []
        return
    assert sender.attempts == [
        {
            "aps": {
                "alert": {"title-loc-key": "Ideas"},
                "sound": "default",
                "interruption-level": "active",
            },
            "kind": "daily_ideas",
        }
    ]
