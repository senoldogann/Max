"""Private atomic storage for the small set of open ideas and daily slot."""

import os
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from maxd.ideas.models import IdeaSpec, StoredIdea

_MAX_OPEN = 20


class _State(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    last_attempt: date | None = None
    ideas: list[StoredIdea] = Field(default_factory=list, max_length=_MAX_OPEN)


def _idea_key(spec: IdeaSpec) -> tuple[str, str, str | None]:
    return spec.kind, spec.prompt, spec.cron if spec.kind == "schedule" else None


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

    def reserve(self, day: date, manual: bool) -> bool:
        """Reserve one UTC day before provider access so a restart cannot repeat it."""
        with self._lock:
            return self._reserve(day, manual)

    def _reserve(self, day: date, manual: bool) -> bool:
        current = self._read()
        if not manual and (
            (current.last_attempt is not None and current.last_attempt >= day)
            or len(current.ideas) >= _MAX_OPEN
        ):
            return False
        self._write(_State(last_attempt=max(current.last_attempt or day, day), ideas=current.ideas))
        return True

    def add(self, batch: list[IdeaSpec], now: datetime) -> None:
        with self._lock:
            self._add(batch, now)

    def _add(self, batch: list[IdeaSpec], now: datetime) -> None:
        current = self._read()
        existing = {
            (i.spec.kind, i.spec.prompt, getattr(i.spec, "cron", None)) for i in current.ideas
        }
        fresh: list[StoredIdea] = []
        for spec in batch:
            key = _idea_key(spec)
            if key not in existing:
                existing.add(key)
                fresh.append(StoredIdea.new(uuid4().hex, now, spec))
        self._write(
            _State(last_attempt=current.last_attempt, ideas=(fresh + current.ideas)[:_MAX_OPEN])
        )

    def take(self, idea_id: str) -> StoredIdea | None:
        """Consume once before dispatch so repeated requests cannot run the idea twice."""
        with self._lock:
            return self._take(idea_id)

    def _take(self, idea_id: str) -> StoredIdea | None:
        current = self._read()
        idea = next((idea for idea in current.ideas if idea.id == idea_id), None)
        if idea is not None:
            self._write(
                _State(
                    last_attempt=current.last_attempt,
                    ideas=[item for item in current.ideas if item.id != idea_id],
                )
            )
        return idea

    def restore(self, idea: StoredIdea) -> None:
        """Put an idea back if a synchronous accept failed before dispatch."""
        with self._lock:
            current = self._read()
            self._write(
                _State(last_attempt=current.last_attempt, ideas=[idea, *current.ideas][:_MAX_OPEN])
            )
