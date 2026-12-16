"""Private atomic storage keeps open ideas bounded and remembers the daily slot."""

import json
import stat
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict

from maxd.ideas import store as idea_store
from maxd.ideas.models import ChatIdea, ScheduleIdea
from maxd.ideas.store import IdeaStore, IdeaStoreError, Reservation, remember


def test_daily_attempt_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "ideas.json"
    today = datetime(2026, 12, 10, 9, tzinfo=UTC).date()
    assert IdeaStore(path).reserve(today, False).taken
    assert not IdeaStore(path).reserve(today, False).taken
    assert IdeaStore(path).reserve(today, True).taken
    assert not IdeaStore(path).reserve(today - timedelta(days=1), False).taken
    assert IdeaStore(path).reserve(today + timedelta(days=1), False).taken
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_reserve_answers_the_attempt_it_replaced(tmp_path: Path) -> None:
    store = IdeaStore(tmp_path / "ideas.json")
    day = date(2026, 12, 12)
    yesterday = day - timedelta(days=1)
    assert store.reserve(yesterday, False) == Reservation(True, None)
    assert store.reserve(day, False) == Reservation(True, yesterday)
    assert store.reserve(day, False) == Reservation(False, day)
    assert store.reserve(day, True) == Reservation(True, day)


def test_release_gives_back_only_the_day_it_reserved(tmp_path: Path) -> None:
    """Task 436: a job refused by a restarting engine undoes its own reserve."""
    store = IdeaStore(tmp_path / "ideas.json")
    day = date(2026, 12, 12)
    yesterday, tomorrow = day - timedelta(days=1), day + timedelta(days=1)
    assert store.reserve(yesterday, False).taken
    # The refused daily check gives the day back, so it can be taken again.
    store.release(day, store.reserve(day, False).before)
    assert store.reserve(day, False) == Reservation(True, yesterday)
    # A refresh refused after today's check ran leaves the day taken.
    store.release(day, store.reserve(day, True).before)
    assert store.reserve(day, False) == Reservation(False, day)
    # A later day recorded since is not undone.
    assert store.reserve(tomorrow, False).taken
    store.release(day, yesterday)
    assert store.reserve(tomorrow, False) == Reservation(False, tomorrow)


def test_only_twenty_distinct_open_ideas_survive(tmp_path: Path) -> None:
    store = IdeaStore(tmp_path / "ideas.json")
    now = datetime.now(UTC)
    for start in range(0, 25, 5):
        store.add(
            [
                ChatIdea(
                    kind="chat",
                    title=f"Idea {n}",
                    why="It saves time.",
                    prompt=f"Do {n}",
                    emoji="🫖",
                )
                for n in range(start, start + 5)
            ],
            now,
            "Europe/Istanbul",
        )
    listed = store.list_open()
    assert len(listed) == 20
    assert {idea.spec.emoji for idea in listed} == {"🫖"}
    glyphs = json.loads((tmp_path / ".ideas-emoji.cache.tmp").read_bytes())
    assert glyphs == {idea.id: "🫖" for idea in listed}
    assert {idea.spec.title for idea in listed} == {f"Idea {n}" for n in range(5, 25)}
    assert not store.reserve(now.date(), False).taken
    already_open = listed[0]
    assert not store.add([already_open.spec], now, "Europe/Istanbul")
    assert store.list_open() == listed
    assert store.take(already_open.id, ()) == already_open
    assert store.take(already_open.id, ()) is None


def _chat(title: str, prompt: str) -> ChatIdea:
    return ChatIdea(kind="chat", title=title, why="It saves time.", prompt=prompt)


def _weekly(cron: str) -> ScheduleIdea:
    return ScheduleIdea(kind="schedule", title="Weekly", why="Why.", prompt="Sum up", cron=cron)


def test_a_dismissed_idea_does_not_come_back(tmp_path: Path) -> None:
    path = tmp_path / "ideas.json"
    now = datetime(2026, 12, 11, 9, tzinfo=UTC)
    IdeaStore(path).add(
        [_chat("Tea", "Plan the tea party"), _weekly("0 9 * * 1")], now, "Europe/Istanbul"
    )
    tea, weekly = IdeaStore(path).list_open()
    assert IdeaStore(path).dismiss(tea.id) == tea
    assert IdeaStore(path).dismiss(tea.id) is None
    assert IdeaStore(path).take(weekly.id, ()) == weekly  # Accepted, not dismissed.

    # The next day's batch, through a reopened store, words the dismissed
    # prompt with other spacing and case.
    again = [_chat("Tea again", "plan  the TEA party"), weekly.spec, _chat("New", "Do new")]
    IdeaStore(path).add(again, now, "Europe/Istanbul")
    assert [idea.spec.title for idea in IdeaStore(path).list_open()] == ["Weekly", "New"]
    assert "tea party" not in path.read_text(encoding="utf-8").casefold()


def test_the_same_prompt_with_another_cron_is_another_idea(tmp_path: Path) -> None:
    store = IdeaStore(tmp_path / "ideas.json")
    now = datetime(2026, 12, 11, 9, tzinfo=UTC)
    store.add([_weekly("0 9 * * 1")], now, "Etc/UTC")
    assert store.dismiss(store.list_open()[0].id) is not None
    store.add([_weekly("0 9 * * 1"), _weekly("0 8 * * 1")], now, "Etc/UTC")
    assert [idea.spec.kind == "schedule" and idea.spec.cron for idea in store.list_open()] == [
        "0 8 * * 1"
    ]


def test_ideas_keep_their_zone_and_an_older_file_still_reads(tmp_path: Path) -> None:
    path = tmp_path / "ideas.json"
    # Written before zones and dismissals were kept, when crons were in UTC.
    _ = path.write_text(
        '{"version":1,"last_attempt":"2026-12-10","ideas":[{"id":"a",'
        '"created_at":"2026-12-10T09:00:00Z","spec":{"kind":"schedule","title":"W",'
        '"why":"Why.","prompt":"Sum up","cron":"0 9 * * 1"}}]}\n',
        encoding="utf-8",
    )
    store = IdeaStore(path)
    assert store.list_open()[0].timezone == "Etc/UTC"
    store.add([_chat("Tea", "Plan tea")], datetime(2026, 12, 11, 9, tzinfo=UTC), "Asia/Tokyo")
    assert [idea.timezone for idea in store.list_open()] == ["Asia/Tokyo", "Etc/UTC"]
    assert store.dismiss("a") is not None
    store.add([_weekly("0 9 * * 1")], datetime(2026, 12, 12, 9, tzinfo=UTC), "Asia/Tokyo")
    assert [idea.spec.title for idea in store.list_open()] == ["Tea"]


def test_dismissed_keys_are_bounded_oldest_first() -> None:
    keys = [f"k{n}" for n in range(500)]
    assert remember(keys, "new") == [*keys[1:], "new"]
    assert remember(["a", "b"], "a") == ["b", "a"]


def test_a_corrupt_file_is_a_store_error_not_a_validation_error(tmp_path: Path) -> None:
    """Task 473 item 3, from the review of PR #338: a corrupt ideas.json
    raised pydantic's ValidationError, the same type a malformed provider
    reply raises, so the ideas run ended blaming the provider."""
    path = tmp_path / "ideas.json"
    _ = path.write_text('{"version":1,"ideas":[{"id":7}]}\n', encoding="utf-8")
    with pytest.raises(IdeaStoreError):
        _ = IdeaStore(path).list_open()
    _ = path.write_bytes(b"\xff\xfe not json")
    with pytest.raises(IdeaStoreError):
        _ = IdeaStore(path).reserve(date(2026, 12, 12), False)


# The strict v1 shape shipped before task 908. This fixture uses chat ideas,
# so the legacy parser needs only the old chat side of the tagged union.
class _LegacyChatSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["chat"]
    title: str
    why: str
    prompt: str


class _LegacyStoredChat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    created_at: datetime
    spec: _LegacyChatSpec
    timezone: str = "Etc/UTC"


class _LegacyIdeas(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    last_attempt: date | None = None
    ideas: list[_LegacyStoredChat]
    dismissed: list[str]


def test_emoji_storage_keeps_old_idea_shape_and_follows_the_open_idea(tmp_path: Path) -> None:
    """Task 908: a rollback still reads ideas; optional glyphs live and die with their IDs."""
    path = tmp_path / "ideas.json"
    glyphs = tmp_path / ".ideas-emoji.cache.tmp"
    now = datetime(2026, 12, 16, 9, tzinfo=UTC)
    spec = ChatIdea(kind="chat", title="Tea", why="Good time.", prompt="Plan tea", emoji="🫖")
    assert IdeaStore(path).add([spec], now, "Etc/UTC")
    reopened = IdeaStore(path)
    (idea,) = reopened.list_open()
    assert idea.spec.emoji == "🫖"
    assert stat.S_IMODE(glyphs.stat().st_mode) == 0o600
    (legacy,) = _LegacyIdeas.model_validate_json(path.read_bytes()).ideas
    assert legacy.id == idea.id and legacy.spec.prompt == idea.spec.prompt
    assert json.loads(glyphs.read_bytes()) == {idea.id: "🫖"}

    taken = reopened.take(idea.id, ())
    assert taken == idea
    assert not glyphs.exists()
    assert taken is not None
    reopened.restore(taken, ())
    assert reopened.list_open() == [idea]
    _ = glyphs.write_text("{", encoding="utf-8")
    (plain,) = reopened.list_open()
    assert plain.spec.emoji is None
    assert reopened.dismiss(idea.id) == plain
    assert not glyphs.exists()


def test_decoration_write_failure_does_not_unpublish_ideas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 908: a failed sidecar write must not report a committed idea as failed."""
    write = idea_store._atomic_write  # pyright: ignore[reportPrivateUsage]

    def without_decoration(path: Path, content: str) -> None:
        if path.name == ".ideas-emoji.cache.tmp":
            raise OSError("fixture: cannot replace cache")
        write(path, content)

    monkeypatch.setattr(idea_store, "_atomic_write", without_decoration)
    store = IdeaStore(tmp_path / "ideas.json")
    spec = ChatIdea(kind="chat", title="Tea", why="Good time.", prompt="Plan tea", emoji="🫖")
    assert store.add([spec], datetime(2026, 12, 16, 9, tzinfo=UTC), "Etc/UTC")
    (idea,) = store.list_open()
    assert idea.spec.title == "Tea" and idea.spec.emoji is None
    assert "idea_emoji_write_failed" in caplog.messages
