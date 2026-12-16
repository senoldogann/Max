"""Private atomic storage for the open ideas, the dismissed ones and the daily slot."""

import json
import logging
import os
import tempfile
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from maxd.erase_generation import ERASE_GENERATION
from maxd.ideas.models import IdeaSpec, StoredIdea, valid_emoji

_LOG = logging.getLogger(__name__)


class IdeaStoreError(RuntimeError):
    """The ideas file exists but does not hold a readable state.

    Its own type, not pydantic's ``ValidationError``: that type also
    means the provider returned malformed suggestions, and a corrupt
    file must not end an ideas run blaming the provider. Callers map it
    like the ``OSError`` of a failed save.
    """


#: Open ideas kept, and the count at which no automatic attempt is due.
MAX_OPEN_IDEAS = 20
#: Dismissed keys kept, oldest dropped first: months of daily batches.
_MAX_DISMISSED = 500
_EMOJI_MAP = TypeAdapter(Annotated[dict[str, str], Field(max_length=MAX_OPEN_IDEAS)])
_MAX_EMOJI_BYTES = 4096


class _State(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    last_attempt: date | None = None
    ideas: list[StoredIdea] = Field(default_factory=list, max_length=MAX_OPEN_IDEAS)
    #: :func:`idea_key` of every idea the owner dismissed, oldest first. A
    #: file written before dismissals were kept has none.
    dismissed: list[str] = Field(default_factory=list, max_length=_MAX_DISMISSED)


@dataclass(frozen=True, slots=True)
class Allowance:
    """The stored daily allowance: the last attempt and the open count."""

    last_attempt: date | None
    open_count: int


@dataclass(frozen=True, slots=True)
class Reservation:
    """The answer to one ``reserve``: whether the day was taken, and the
    attempt recorded before it, read in the same locked step."""

    taken: bool
    before: date | None


def idea_key(spec: IdeaSpec) -> str:
    """One idea's identity: its kind, prompt and cron, ignoring case and spacing.

    Hashed, so the file keeps no text of an idea the owner turned down.
    """
    cron = spec.cron if spec.kind == "schedule" else ""
    prompt = " ".join(spec.prompt.split()).casefold()
    return sha256("\0".join((spec.kind, prompt, cron)).encode()).hexdigest()


def fresh_ideas(
    batch: list[IdeaSpec], ideas: list[StoredIdea], dismissed: list[str]
) -> list[IdeaSpec]:
    """The ideas in ``batch`` that are not open, not dismissed and not repeated."""
    seen = {idea_key(idea.spec) for idea in ideas} | set(dismissed)
    fresh: list[IdeaSpec] = []
    for spec in batch:
        key = idea_key(spec)
        if key not in seen:
            seen.add(key)
            fresh.append(spec)
    return fresh


def known_idea(
    variants: tuple[IdeaSpec, ...], ideas: list[StoredIdea], dismissed: list[str]
) -> bool:
    """Whether any wording in ``variants`` of one idea is open or was dismissed."""
    seen = {idea_key(idea.spec) for idea in ideas} | set(dismissed)
    return any(idea_key(variant) in seen for variant in variants)


def remember(dismissed: list[str], key: str) -> list[str]:
    """``dismissed`` with ``key`` as its newest entry, within the bound."""
    return [*(item for item in dismissed if item != key), key][-_MAX_DISMISSED:]


def _find(ideas: list[StoredIdea], idea_id: str) -> StoredIdea | None:
    return next((idea for idea in ideas if idea.id == idea_id), None)


def _without(ideas: list[StoredIdea], idea_id: str) -> list[StoredIdea]:
    return [idea for idea in ideas if idea.id != idea_id]


def restored_state(state: _State, idea: StoredIdea, retired: tuple[IdeaSpec, ...]) -> _State:
    """``state`` with ``idea`` open again and its retired key un-dismissed.

    Undoes ``take``: the idea is open again, once, and a built-in idea's key
    is no longer dismissed. Restoring twice keeps one copy.
    """
    key = idea_key(idea.spec)
    dismissed = (
        [item for item in state.dismissed if item != key]
        if known_idea(retired, [idea], [])
        else state.dismissed
    )
    ideas = [idea, *_without(state.ideas, idea.id)][:MAX_OPEN_IDEAS]
    return _State(last_attempt=state.last_attempt, ideas=ideas, dismissed=dismissed)


def _atomic_write(path: Path, text: str) -> None:
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".ideas-", suffix=".tmp")
    scratch = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            _ = handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(scratch, path)
    finally:
        scratch.unlink(missing_ok=True)


def _emoji_path(ideas_path: Path) -> Path:
    # Shipped engines erase .ideas-*.tmp, even after rolling back from this
    # version. The cache matches that glob but never a generated scratch name.
    return ideas_path.with_name(f".{ideas_path.stem}-emoji.cache.tmp")


def _read_emoji_map(path: Path) -> dict[str, str]:
    """Read bounded optional metadata; a damaged decoration cannot hide the ideas."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(_MAX_EMOJI_BYTES + 1)
        if len(raw) > _MAX_EMOJI_BYTES:
            raise ValueError("Idea decorations exceed their size bound.")
        return _EMOJI_MAP.validate_json(raw, strict=True)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        _LOG.warning("idea_emoji_read_failed")
        return {}


def _with_emoji(idea: StoredIdea, glyphs: dict[str, str]) -> StoredIdea:
    glyph = valid_emoji(glyphs.get(idea.id))
    if idea.spec.emoji == glyph:
        return idea
    return idea.model_copy(update={"spec": idea.spec.model_copy(update={"emoji": glyph})})


@dataclass(frozen=True, slots=True)
class IdeaStore:
    """Atomic file store; routes call it on worker threads, off the event loop.

    Each read-modify-write holds the store's lock, so two threads cannot
    both take one idea or lose each other's update.
    """

    path: Path
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, compare=False)

    def _read(self) -> _State:
        try:
            return _State.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return _State()
        except ValidationError as error:
            raise IdeaStoreError("the ideas file is corrupt") from error

    def _read_ideas(self) -> _State:
        current = self._read()
        if not current.ideas:
            return current
        glyphs = _read_emoji_map(_emoji_path(self.path))
        return current.model_copy(
            update={"ideas": [_with_emoji(idea, glyphs) for idea in current.ideas]}
        )

    def _write(self, state: _State) -> None:
        _atomic_write(self.path, state.model_dump_json() + "\n")

    def _write_ideas(self, state: _State) -> None:
        self._write(state)
        # Ideas are committed at this point. A decoration write must not roll
        # back a dismissal/accept or report a committed publication as failed.
        glyphs = {idea.id: glyph for idea in state.ideas if (glyph := idea.spec.emoji) is not None}
        path = _emoji_path(self.path)
        try:
            if glyphs:
                _atomic_write(path, json.dumps(glyphs, ensure_ascii=False) + "\n")
            else:
                path.unlink(missing_ok=True)
        except OSError:
            _LOG.warning("idea_emoji_write_failed")

    @contextmanager
    def locked(self) -> Generator[None]:
        """Hold the store's lock: the owner erase keeps every write out until
        the file is gone."""
        with self._lock:
            yield

    def list_open(self) -> list[StoredIdea]:
        # Read the ideas file and its optional decoration snapshot together.
        with self._lock:
            return self._read_ideas().ideas

    def open_ids(self) -> set[str]:
        """The IDs for daily delivery; do not hydrate optional idea decorations."""
        return {idea.id for idea in self._read().ideas}

    def allowance(self) -> Allowance:
        """The stored allowance the daily decision reads, in one snapshot."""
        current = self._read()
        return Allowance(current.last_attempt, len(current.ideas))

    def reserve(self, day: date, manual: bool) -> Reservation:
        """Reserve one local day before provider access so a restart cannot repeat it."""
        with self._lock:
            current = self._read()
            if not manual and (
                (current.last_attempt is not None and current.last_attempt >= day)
                or len(current.ideas) >= MAX_OPEN_IDEAS
            ):
                return Reservation(False, current.last_attempt)
            last = max(current.last_attempt or day, day)
            self._write(_State(last_attempt=last, ideas=current.ideas, dismissed=current.dismissed))
            return Reservation(True, current.last_attempt)

    def release(self, day: date, before: date | None) -> None:
        """Give back the attempt reserved for ``day`` when its job never started.

        ``before`` is what that reserve answered. A later attempt recorded
        since is left alone.
        """
        with self._lock:
            current = self._read()
            if current.last_attempt != day:
                return
            self._write(
                _State(last_attempt=before, ideas=current.ideas, dismissed=current.dismissed)
            )

    def add(
        self, batch: list[IdeaSpec], now: datetime, zone: str, read_at: int | None = None
    ) -> bool:
        """Publish new ideas; false when none are admitted."""
        return self._add(batch, now, zone, read_at, None)

    def add_daily(
        self, batch: list[IdeaSpec], now: datetime, zone: str, read_at: int | None,
        stage: Callable[[tuple[str, ...], datetime], None],
    ) -> bool:  # fmt: skip
        """Stage a notification for an automatic batch before its atomic replace."""
        return self._add(batch, now, zone, read_at, stage)

    def _add(
        self, batch: list[IdeaSpec], now: datetime, zone: str, read_at: int | None,
        stage: Callable[[tuple[str, ...], datetime], None] | None,
    ) -> bool:  # fmt: skip
        with self._lock:
            if ERASE_GENERATION.moved_since(read_at):
                return False
            current = self._read_ideas()
            fresh = [
                StoredIdea.new(uuid4().hex, now, spec, zone)
                for spec in fresh_ideas(batch, current.ideas, current.dismissed)
            ]
            if not fresh:
                return False
            if stage is not None:
                stage(tuple(idea.id for idea in fresh[:MAX_OPEN_IDEAS]), now)
            ideas = (fresh + current.ideas)[:MAX_OPEN_IDEAS]
            self._write_ideas(
                _State(last_attempt=current.last_attempt, ideas=ideas, dismissed=current.dismissed)
            )
            return True

    def offer(
        self, spec: IdeaSpec, variants: tuple[IdeaSpec, ...], now: datetime, zone: str
    ) -> bool:
        """Publish one built-in idea unless any of its ``variants`` (the same idea
        in each language it ships in) is open or dismissed, or the list is full.

        Returns whether it was published; nothing is written when it was not.
        """
        with self._lock:
            current = self._read()
            if known_idea(variants, current.ideas, current.dismissed):
                return False
            if len(current.ideas) >= MAX_OPEN_IDEAS:
                return False
            # The built-in idea has no emoji, and admission cannot evict other IDs.
            idea = StoredIdea.new(uuid4().hex, now, spec, zone)
            self._write(
                _State(
                    last_attempt=current.last_attempt,
                    ideas=[idea, *current.ideas],
                    dismissed=current.dismissed,
                )
            )
            return True

    def take(self, idea_id: str, retired: tuple[IdeaSpec, ...]) -> StoredIdea | None:
        """Consume once before dispatch so repeated requests cannot run the idea twice.

        A taken idea that is one of ``retired`` (a built-in idea, in each wording
        it ships in) is remembered like a dismissed one in the same write, so it
        is never offered again, even after the owner deletes what it created.
        """
        with self._lock:
            current = self._read_ideas()
            idea = _find(current.ideas, idea_id)
            if idea is not None:
                ideas = _without(current.ideas, idea_id)
                dismissed = (
                    remember(current.dismissed, idea_key(idea.spec))
                    if known_idea(retired, [idea], [])
                    else current.dismissed
                )
                self._write_ideas(
                    _State(last_attempt=current.last_attempt, ideas=ideas, dismissed=dismissed)
                )
            return idea

    def dismiss(self, idea_id: str) -> StoredIdea | None:
        """Remove an idea and remember it, so a later batch cannot bring it back."""
        with self._lock:
            current = self._read_ideas()
            idea = _find(current.ideas, idea_id)
            if idea is not None:
                ideas = _without(current.ideas, idea_id)
                dismissed = remember(current.dismissed, idea_key(idea.spec))
                self._write_ideas(
                    _State(last_attempt=current.last_attempt, ideas=ideas, dismissed=dismissed)
                )
            return idea

    def restore(
        self, idea: StoredIdea, retired: tuple[IdeaSpec, ...], read_at: int | None = None
    ) -> None:
        """Put an idea back if a synchronous accept failed before dispatch,
        removing the retired key ``take`` added for a built-in idea.

        ``read_at`` is the erase generation before ``take``: an erase that ran
        since then removed ideas.json, so restoring would put erased ideas back
        (recheck-386-r3)."""
        with self._lock:
            if ERASE_GENERATION.moved_since(read_at):
                return
            self._write_ideas(restored_state(self._read_ideas(), idea, retired))
