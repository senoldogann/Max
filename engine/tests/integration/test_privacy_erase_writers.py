"""Writers in flight when the owner erases Max must not bring the owner's data back.

Found by the attacker probes of review-386 (finding 5): a chat memory edit, an
owner MEMORY.md save, an idea dismiss and an ideas job each read the owner's
data on a worker thread, and wrote it back after POST /v1/privacy/erase had
removed it. Each test pauses the writer between its read and its write, starts
the erase on another thread, waits until the erase finished or is waiting for
the lock the writer holds, then lets the writer finish.
"""

import json
import sqlite3
import threading
from collections.abc import AsyncIterator, Callable, Generator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.erase_generation import ERASE_GENERATION
from maxd.ideas.models import parse_ideas
from maxd.ideas.store import IdeaStore
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory import writer as writer_module
from maxd.memory.entries import Op, line_hash
from maxd.memory.files import MemoryChangedError
from maxd.memory.writer import MemoryWriter
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, Provider, StreamEvent, TextDelta
from maxd.schedules.models import GoalSpec
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.goals import GoalStore
from maxd.store.local_token import ensure_local_token
from maxd.store.memory_history import MemoryHistoryStore
from support.waits import HANG_GUARD_SECONDS

OLD = "zqmOLDFACTzq"
NEW = "zqmNEWFACTzq"
IDEA = "zqmIDEATITLEzq"
GOAL = "zqmGOALTITLEzq"


class EchoIdeas:
    """Three ideas built from the job's input, as a model would write them."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        seen = " ".join(marker for marker in (OLD, GOAL) if marker in messages[-1].text)
        ideas = [
            {"kind": "chat", "title": f"Idea {n}", "why": f"About {seen}", "prompt": seen or "p"}
            for n in range(3)
        ]
        yield TextDelta(json.dumps(ideas))
        yield Done()


class Race:
    """One paused writer, one erase on its own thread, and what each did."""

    def __init__(self) -> None:
        self.paused = threading.Event()
        self.release = threading.Event()
        self.settled = threading.Event()
        self.writer: int | None = None
        self.erased: list[httpx.Response] = []

    def pause(self) -> bool:
        """Pause the first caller until released; later callers pass."""
        if self.paused.is_set():
            return False
        self.writer = threading.get_ident()
        self.paused.set()
        assert self.release.wait(HANG_GUARD_SECONDS)
        return True

    def note_lock(self) -> None:
        # Another thread asks for the writer's lock while it is paused: the erase.
        if self.paused.is_set() and threading.get_ident() != self.writer:
            self.settled.set()

    def erase(self, client: httpx.Client, headers: dict[str, str]) -> threading.Thread:
        def run() -> None:
            try:
                self.erased.append(
                    client.post("/v1/privacy/erase", headers=headers, json={"confirm": "erase"})
                )
            finally:
                self.settled.set()

        thread = threading.Thread(target=run)
        thread.start()
        return thread


def _watched(original: Callable[..., Any], race: Race) -> Callable[..., Any]:
    @contextmanager
    def locked(self: object, *args: Any, **kwargs: Any) -> Generator[None]:
        race.note_lock()
        with original(self, *args, **kwargs):
            yield

    return locked


def _watch(monkeypatch: pytest.MonkeyPatch, owner: type, race: Race) -> None:
    """Note the erase asking for ``owner.locked``; code without it is left alone."""
    original = cast(Callable[..., Any] | None, getattr(owner, "locked", None))
    if original is not None:
        monkeypatch.setattr(owner, "locked", _watched(original, race), raising=False)


def _app(
    data: Path, provider: Provider | None = None
) -> tuple[httpx.Client, Settings, dict[str, str]]:
    settings = Settings(data_dir=data, log_dir=data.parent / "logs")
    application = create_app(settings, provider)
    # Today's automatic ideas attempt is spent, so no startup tick races the test.
    _ = IdeaStore(data / "ideas.json").reserve(datetime.now().astimezone().date(), False)
    token = ensure_local_token(DeviceTokenStore(settings.database_path), data)
    headers = {"X-Max-API": "3", "Authorization": f"Bearer {token.read_text().strip()}"}
    return cast(httpx.Client, TestClient(application)), settings, headers


def _memory_with(fact: str) -> str:
    template = (DEFAULT_TEMPLATES_DIR / "MEMORY.md").read_text(encoding="utf-8")
    line = f"## About you\n\n- Lives in {fact}. _said · 2026-12-01 · home-city_\n"
    return template.replace("## About you\n", line)


def _race(race: Race, writer: threading.Thread, erase: Callable[[], threading.Thread]) -> None:
    """Writer paused, erase started and settled, writer released, both joined."""
    erasing: threading.Thread | None = None
    try:
        writer.start()
        assert race.paused.wait(HANG_GUARD_SECONDS)
        erasing = erase()
        assert race.settled.wait(HANG_GUARD_SECONDS)
    finally:
        race.release.set()
        writer.join(HANG_GUARD_SECONDS)
        if erasing is not None:
            erasing.join(HANG_GUARD_SECONDS)
    assert not writer.is_alive() and erasing is not None and not erasing.is_alive()


def _files_with(root: Path, markers: tuple[str, ...]) -> list[str]:
    """Every file under ``root`` holding one of ``markers``."""
    return sorted(
        str(path.relative_to(root))
        for path in root.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and any(marker.encode() in path.read_bytes() for marker in markers)
    )


def _changes_with(settings: Settings, markers: tuple[str, ...]) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(settings.database_path)) as db:
        rows = db.execute("SELECT before_text, after_text FROM memory_changes").fetchall()
    return [row for row in rows if any(marker in str(row) for marker in markers)]


def _assert_erased(race: Race, settings: Settings, markers: tuple[str, ...]) -> None:
    assert [response.status_code for response in race.erased] == [200]
    assert _files_with(settings.data_dir, markers) == []
    assert _changes_with(settings, markers) == []


def test_chat_memory_edit_in_flight_leaves_nothing_after_the_erase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by the review-386 attacker probe: a chat run's memory edit paused
    between its read and its pending row wrote the edited fact and its history
    row back after the erase."""
    client, settings, local = _app(tmp_path / "data")
    race = Race()
    original = MemoryHistoryStore.insert_pending

    def preempted(self: MemoryHistoryStore, *args: Any, **kwargs: Any) -> Any:
        race.pause()
        return original(self, *args, **kwargs)

    monkeypatch.setattr(MemoryHistoryStore, "insert_pending", preempted)
    _watch(monkeypatch, MemoryFiles, race)
    with client:
        files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
        _ = (settings.data_dir / "MEMORY.md").write_text(_memory_with(OLD), encoding="utf-8")
        history = MemoryHistoryStore(settings.database_path)
        writer = MemoryWriter.production(files, history, settings.data_dir / "memory-backups")
        op = Op(
            kind="update",
            key="home-city",
            text=f"Lives in {NEW}.",
            source="said",
            bases=(("home-city", line_hash(f"Lives in {OLD}.")),),
            evidence_at=datetime.now(UTC),
        )
        outcome: list[object] = []

        def edit() -> None:
            try:
                outcome.append(writer.apply((op,), actor="chat", owner_messages=(), copy_keys=None))
            except Exception as error:
                outcome.append(error)

        _race(race, threading.Thread(target=edit), lambda: race.erase(client, local))
    _assert_erased(race, settings, (OLD, NEW))


def test_owner_memory_save_in_flight_leaves_nothing_after_the_erase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by the review-386 attacker probe: an owner MEMORY.md save paused
    before its backup wrote the pre-erase memory into memory-backups after
    the erase."""
    client, settings, local = _app(tmp_path / "data")
    race = Race()
    original = writer_module.back_up

    def preempted(*args: Any, **kwargs: Any) -> Any:
        race.pause()
        return original(*args, **kwargs)

    monkeypatch.setattr(writer_module, "back_up", preempted)
    _watch(monkeypatch, MemoryFiles, race)
    with client:
        _ = (settings.data_dir / "MEMORY.md").write_text(_memory_with(OLD), encoding="utf-8")
        sha = client.get("/v1/memory/memory", headers=local).json()["sha256"]
        body = {"content": "# Memory\n\nrewritten\n", "base_sha256": sha}
        saved: list[int] = []

        def save() -> None:
            saved.append(client.put("/v1/memory/memory", headers=local, json=body).status_code)

        _race(race, threading.Thread(target=save), lambda: race.erase(client, local))
    _assert_erased(race, settings, (OLD,))


def test_idea_dismiss_in_flight_leaves_nothing_after_the_erase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by the review-386 attacker probe: an idea dismiss paused before
    its write put the pre-erase ideas back into ideas.json after the erase."""
    client, settings, local = _app(tmp_path / "data")
    race = Race()
    with client:
        batch = [
            {"kind": "chat", "title": f"{IDEA} {n}", "why": "w", "prompt": f"p{n}"}
            for n in range(3)
        ]
        specs = parse_ideas(json.dumps(batch))
        _ = IdeaStore(settings.data_dir / "ideas.json").add(specs, datetime.now(UTC), "Etc/UTC")
        first = client.get("/v1/ideas", headers=local).json()[0]["id"]
        original = IdeaStore._write  # pyright: ignore[reportPrivateUsage]

        def preempted(self: IdeaStore, state: Any) -> None:
            race.pause()
            original(self, state)

        monkeypatch.setattr(IdeaStore, "_write", preempted)
        _watch(monkeypatch, IdeaStore, race)
        answered: list[int] = []

        def dismiss() -> None:
            answered.append(client.post(f"/v1/ideas/{first}/dismiss", headers=local).status_code)

        _race(race, threading.Thread(target=dismiss), lambda: race.erase(client, local))
    _assert_erased(race, settings, (IDEA,))


def test_ideas_job_built_before_the_erase_writes_nothing_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by the review-386 attacker probe: an ideas refresh that read
    MEMORY.md and the goals, then waited on its day reservation while the
    erase ran, sent them to the provider and wrote ideas built from them."""
    client, settings, local = _app(tmp_path / "data", EchoIdeas())
    race = Race()
    original = IdeaStore.reserve

    def preempted(self: IdeaStore, *args: Any, **kwargs: Any) -> Any:
        race.pause()
        return original(self, *args, **kwargs)

    monkeypatch.setattr(IdeaStore, "reserve", preempted)
    with client:
        _ = (settings.data_dir / "MEMORY.md").write_text(_memory_with(OLD), encoding="utf-8")
        goal = GoalSpec(title=GOAL, category="x", status="active")
        _ = GoalStore(settings.database_path).create(goal)
        refreshed: list[httpx.Response] = []

        def refresh() -> None:
            refreshed.append(client.post("/v1/ideas/refresh", headers=local))

        # The job holds no lock while it waits: the erase finishes first.
        _race(race, threading.Thread(target=refresh), lambda: race.erase(client, local))
        answer = refreshed[0]
        if answer.status_code == 202:
            # The job ran: wait for its run to end, so its ideas are written.
            key = answer.json()["run_id"]
            assert client.get(f"/v1/runs/{key}/events", headers=local).status_code == 200
    _assert_erased(race, settings, (OLD, GOAL))


def test_a_memory_edit_read_before_an_erase_is_refused_after_it(tmp_path: Path) -> None:
    """review-386 finding 5: a run's memory edit that read MEMORY.md before the
    erase and reached the lock after it wrote its old fact into the fresh file."""
    data = tmp_path / "data"
    files = MemoryFiles(data, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    settings = Settings(data_dir=data)
    writer = MemoryWriter.production(
        files, MemoryHistoryStore(settings.database_path), data / "memory-backups"
    )
    op = Op(
        kind="add",
        key="home-city",
        text=f"Lives in {OLD}.",
        section="About you",
        source="said",
        evidence_at=datetime.now(UTC),
    )
    read_at = ERASE_GENERATION.current()
    _ = ERASE_GENERATION.advance()
    with pytest.raises(MemoryChangedError):
        _ = writer.apply((op,), actor="chat", owner_messages=(), copy_keys=None, read_at=read_at)
    assert OLD not in (data / "MEMORY.md").read_text(encoding="utf-8")
