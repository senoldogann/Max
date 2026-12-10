"""Private atomic storage keeps open ideas bounded and remembers the daily slot."""

import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.ideas.models import ChatIdea
from maxd.ideas.store import IdeaStore


def test_daily_attempt_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "ideas.json"
    today = datetime(2026, 12, 10, 9, tzinfo=UTC).date()
    assert IdeaStore(path).reserve(today, False)
    assert not IdeaStore(path).reserve(today, False)
    assert IdeaStore(path).reserve(today, True)
    assert not IdeaStore(path).reserve(today - timedelta(days=1), False)
    assert IdeaStore(path).reserve(today + timedelta(days=1), False)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_only_twenty_distinct_open_ideas_survive(tmp_path: Path) -> None:
    store = IdeaStore(tmp_path / "ideas.json")
    now = datetime.now(UTC)
    for start in range(0, 25, 5):
        store.add(
            [
                ChatIdea(kind="chat", title=f"Idea {n}", why="It saves time.", prompt=f"Do {n}")
                for n in range(start, start + 5)
            ],
            now,
        )
    listed = store.list_open()
    assert len(listed) == 20
    assert {idea.spec.title for idea in listed} == {f"Idea {n}" for n in range(5, 25)}
    assert not store.reserve(now.date(), False)
    already_open = listed[0]
    store.add([already_open.spec], now)
    assert store.list_open() == listed
    assert store.take(already_open.id) == already_open
    assert store.take(already_open.id) is None
