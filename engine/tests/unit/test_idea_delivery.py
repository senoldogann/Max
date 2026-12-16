"""Task 211: daily Idea admission and delivery survive restart and quiet hours."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.ideas.delivery import IdeaDelivery, delivery_day
from maxd.ideas.models import ChatIdea
from maxd.ideas.push_settings import IdeaPushSettings
from maxd.ideas.store import IdeaStore
from maxd.store.db import connect, migrate


def at(iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(UTC)


def idea(word: str) -> ChatIdea:
    return ChatIdea(kind="chat", title=word, why="Try it", prompt=word)


@pytest.fixture
def stores(tmp_path: Path) -> tuple[IdeaStore, IdeaDelivery]:
    db = tmp_path / "max.sqlite3"
    with closing(connect(db)) as connection:
        migrate(connection)
    return IdeaStore(tmp_path / "ideas.json"), IdeaDelivery(db)


@pytest.mark.parametrize(
    ("stamp", "zone", "day"),
    [
        ("2026-03-28T21:59:59+02:00", "Europe/Helsinki", "2026-03-28"),
        ("2026-03-28T22:00:00+02:00", "Europe/Helsinki", None),
        ("2026-03-29T08:59:59+03:00", "Europe/Helsinki", None),
        ("2026-03-29T09:00:00+03:00", "Europe/Helsinki", "2026-03-29"),
        ("2026-03-29T06:00:00+00:00", "Europe/London", None),
        ("2026-10-25T09:00:00+02:00", "Europe/Helsinki", "2026-10-25"),
        ("2026-10-25T09:00:00+02:00", "not/a-zone", None),
    ],
)
def test_quiet_edges_follow_mac_zone_and_dst(stamp: str, zone: str, day: str | None) -> None:
    assert delivery_day(at(stamp), zone) == day


def test_hold_then_claim_once_after_a_restart(stores: tuple[IdeaStore, IdeaDelivery]) -> None:
    ideas, delivery = stores
    night = at("2026-03-28T22:00:00+02:00")
    assert ideas.add_daily([idea("First")], night, "Europe/Helsinki", None, delivery.stage)
    assert delivery.claim(ideas, night, "Europe/Helsinki", True) is None
    assert delivery.claim(ideas, at("2026-03-29T08:59:59+03:00"), "Europe/Helsinki", True) is None
    morning = at("2026-03-29T09:00:00+03:00")
    assert ideas.add_daily([idea("Second")], morning, "Europe/Helsinki", None, delivery.stage)
    reopened = IdeaDelivery(delivery.path)
    claim = reopened.claim(ideas, morning, "Europe/Helsinki", True)
    assert claim is not None
    assert claim == ideas.list_open()[1].id
    assert delivery.claim(ideas, morning, "Europe/Helsinki", True) is None
    assert delivery.claim(ideas, morning.replace(day=30), "Europe/Helsinki", True) is None


@pytest.mark.parametrize("reason", ["dismissed", "erased", "disabled", "failed_replace", "manual"])
def test_missing_or_ineligible_idea_never_notifies(
    stores: tuple[IdeaStore, IdeaDelivery], reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    ideas, delivery = stores
    now = at("2026-12-15T10:00:00+00:00")
    if reason == "manual":
        assert ideas.add([idea("Manual")], now, "Etc/UTC")
    elif reason == "failed_replace":

        def denied(store: IdeaStore, state: object) -> None:
            raise OSError("test interrupted replacement")

        monkeypatch.setattr(IdeaStore, "_write", denied)
        with pytest.raises(OSError, match="test interrupted"):
            ideas.add_daily([idea("Failed")], now, "Etc/UTC", None, delivery.stage)
    else:
        assert ideas.add_daily([idea("Private")], now, "Etc/UTC", None, delivery.stage)
        if reason == "dismissed":
            assert ideas.dismiss(ideas.list_open()[0].id) is not None
            assert not ideas.add_daily([idea("Private")], now, "Etc/UTC", None, delivery.stage)
        if reason == "erased":
            ideas.path.unlink()
        if reason == "disabled":
            assert delivery.claim(ideas, now, "Etc/UTC", False) is None
    assert delivery.claim(ideas, now, "Etc/UTC", True) is None


def test_ledger_keeps_only_safe_status_and_never_resends(
    stores: tuple[IdeaStore, IdeaDelivery],
) -> None:
    ideas, delivery = stores
    now = at("2026-12-15T10:00:00+00:00")
    assert ideas.add_daily([idea("private_title")], now, "Etc/UTC", None, delivery.stage)
    claimed = delivery.claim(ideas, now, "Etc/UTC", True)
    assert claimed is not None
    delivery.record(claimed, "unknown", None, now)
    with closing(sqlite3.connect(delivery.path)) as conn:
        assert conn.execute(
            "SELECT kind, state, apns_status, reason FROM idea_pushes"
        ).fetchone() == ("idea", "unknown", None, "unknown")
        assert "private_title" not in repr(conn.execute("SELECT * FROM idea_pushes").fetchall())
    assert IdeaDelivery(delivery.path).claim(ideas, now, "Etc/UTC", True) is None


def test_a_pending_batch_still_qualifies_when_one_idea_remains(
    stores: tuple[IdeaStore, IdeaDelivery],
) -> None:
    ideas, delivery = stores
    now = at("2026-12-15T10:00:00+00:00")
    assert ideas.add_daily([idea("First"), idea("Second")], now, "Etc/UTC", None, delivery.stage)
    first, second = ideas.list_open()
    assert ideas.dismiss(first.id) == first
    assert ideas.list_open() == [second]
    assert delivery.claim(ideas, now, "Etc/UTC", True) == first.id


def test_pause_keeps_first_accepted_clock_after_ledger_pruning(
    stores: tuple[IdeaStore, IdeaDelivery],
) -> None:
    ideas, delivery = stores
    prefs = IdeaPushSettings(delivery.path)
    day = at("2026-03-20T14:00:00+02:00")
    assert not prefs.enabled()
    prefs.set_enabled(True, day - timedelta(seconds=1))
    assert prefs.enabled()
    assert ideas.add_daily([idea("First")], day, "Europe/Helsinki", None, delivery.stage)
    claim = delivery.claim(ideas, day, "Europe/Helsinki", True)
    assert claim is not None
    delivery.record(claim, "accepted", 200, day)
    future = at("2026-04-03T00:00:00+03:00")
    assert not prefs.paused(future - timedelta(seconds=1), "Europe/Helsinki")
    assert prefs.paused(future, "Europe/Helsinki")
    assert delivery.claim(ideas, future + timedelta(days=61), "Europe/Helsinki", True) is None
    assert prefs.paused(future + timedelta(days=61), "Europe/Helsinki")
    prefs.set_enabled(False, future + timedelta(days=61))
    prefs.set_enabled(True, future + timedelta(days=61, seconds=1))
    assert not prefs.paused(future + timedelta(days=61, seconds=1), "Europe/Helsinki")


def test_late_acceptance_cannot_undo_a_response_while_sending(
    stores: tuple[IdeaStore, IdeaDelivery],
) -> None:
    ideas, delivery = stores
    prefs = IdeaPushSettings(delivery.path)
    day = at("2026-12-01T10:00:00+00:00")
    assert ideas.add_daily([idea("First")], day, "Etc/UTC", None, delivery.stage)
    claim = delivery.claim(ideas, day, "Etc/UTC", True)
    assert claim is not None
    prefs.responded(day + timedelta(seconds=1))
    delivery.record(claim, "accepted", 200, day + timedelta(seconds=2))
    assert not prefs.paused(day + timedelta(days=15), "Etc/UTC")
