"""Private atomic storage for the open ideas, the dismissed ones and the daily slot."""

import os
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.ideas.models import IdeaSpec, StoredIdea


class IdeaStoreError(RuntimeError):
    """The ideas file exists but does not hold a readable state.

    Its own type, not pydantic's ``ValidationError``: that type also
    means the provider returned malformed suggestions, and a corrupt
    file must not end an ideas run blaming the provider. Callers map it
    like the ``OSError`` of a failed save.
    """


_MAX_OPEN = 20
#: Dismissed keys kept, oldest dropped first: months of daily batches.
_MAX_DISMISSED = 500


class _State(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    last_attempt: date | None = None
    ideas: list[StoredIdea] = Field(default_factory=list, max_length=_MAX_OPEN)
    #: :func:`idea_key` of every idea the owner dismissed, oldest first. A
    #: file written before dismissals were kept has none.
    dismissed: list[str] = Field(default_factory=list, max_length=_MAX_DISMISSED)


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

    def _write(self, state: _State) -> None:
        descriptor, name = tempfile.mkstemp(dir=self.path.parent, prefix=".ideas-", suffix=".tmp")
        scratch = Path(name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                _ = handle.write(state.model_dump_json() + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(scratch, self.path)
        finally:
            scratch.unlink(missing_ok=True)

    def list_open(self) -> list[StoredIdea]:
        # A replace is atomic, so a read needs no lock.
        return self._read().ideas

    def reserve(self, day: date, manual: bool) -> Reservation:
        """Reserve one local day before provider access so a restart cannot repeat it."""
        with self._lock:
            current = self._read()
            if not manual and (
                (current.last_attempt is not None and current.last_attempt >= day)
                or len(current.ideas) >= _MAX_OPEN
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

    def add(self, batch: list[IdeaSpec], now: datetime, zone: str) -> None:
        """Publish the new ideas of ``batch``; their crons are in ``zone``."""
        with self._lock:
            current = self._read()
            fresh = [
                StoredIdea.new(uuid4().hex, now, spec, zone)
                for spec in fresh_ideas(batch, current.ideas, current.dismissed)
            ]
            ideas = (fresh + current.ideas)[:_MAX_OPEN]
            self._write(
                _State(last_attempt=current.last_attempt, ideas=ideas, dismissed=current.dismissed)
            )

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
            if len(current.ideas) >= _MAX_OPEN:
                return False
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
            current = self._read()
            idea = _find(current.ideas, idea_id)
            if idea is not None:
                ideas = _without(current.ideas, idea_id)
                dismissed = (
                    remember(current.dismissed, idea_key(idea.spec))
                    if known_idea(retired, [idea], [])
                    else current.dismissed
                )
                self._write(
                    _State(last_attempt=current.last_attempt, ideas=ideas, dismissed=dismissed)
                )
            return idea

    def dismiss(self, idea_id: str) -> StoredIdea | None:
        """Remove an idea and remember it, so a later batch cannot bring it back."""
        with self._lock:
            current = self._read()
            idea = _find(current.ideas, idea_id)
            if idea is not None:
                ideas = _without(current.ideas, idea_id)
                dismissed = remember(current.dismissed, idea_key(idea.spec))
                self._write(
                    _State(last_attempt=current.last_attempt, ideas=ideas, dismissed=dismissed)
                )
            return idea

    def restore(self, idea: StoredIdea) -> None:
        """Put an idea back if a synchronous accept failed before dispatch."""
        with self._lock:
            current = self._read()
            ideas = [idea, *current.ideas][:_MAX_OPEN]
            self._write(
                _State(last_attempt=current.last_attempt, ideas=ideas, dismissed=current.dismissed)
            )
