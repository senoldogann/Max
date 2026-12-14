"""A schedule is eligible for playback only after two equivalent finished runs."""

import hashlib
import logging
import os
import stat
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from maxd.browser.replay_recipe import MAX_RECORD_BYTES, ReplayRecipe
from maxd.schedules.models import ScheduleSpec

_LOG = logging.getLogger(__name__)


class Recording(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    config: str
    run_id: str
    recipe: ReplayRecipe
    matched: bool


def schedule_fingerprint(schedule: ScheduleSpec) -> str:
    """Pin the prompt, goal ID and all configuration, never transient run counts."""
    fields = set(ScheduleSpec.model_fields)
    body = schedule.model_dump_json(include=fields)
    return hashlib.sha256(body.encode()).hexdigest()


def observed(
    previous: Recording | None,
    config: str,
    run_id: str,
    recipe: ReplayRecipe,
) -> Recording:
    """Use a distinct done run, never the same completion seen twice."""
    if previous is not None and previous.run_id == run_id:
        return previous
    matches = previous is not None and previous.config == config and previous.recipe == recipe
    return Recording(config=config, run_id=run_id, recipe=recipe, matched=matches)


def ready(recording: Recording | None, config: str) -> ReplayRecipe | None:
    if recording is not None and recording.config == config and recording.matched:
        return recording.recipe
    return None


class ScheduleRecordings:
    """Local recording state is separate from the owner's actual schedule."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _path(self, schedule_id: str) -> Path:
        identity = hashlib.sha256(schedule_id.encode()).hexdigest()
        return self.directory / f"{identity}.json"

    def read(self, schedule_id: str) -> Recording | None:
        try:
            descriptor = os.open(
                self._path(schedule_id), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            )
            with os.fdopen(descriptor, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    return None
                raw = stream.read(MAX_RECORD_BYTES + 1)
                if len(raw) > MAX_RECORD_BYTES:
                    return None
                return Recording.model_validate_json(raw)
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            _LOG.warning("browser_schedule_recording_unreadable")
            return None

    def write(self, schedule_id: str, state: Recording) -> None:
        payload = state.model_dump_json().encode()
        if len(payload) > MAX_RECORD_BYTES:
            self.clear(schedule_id)
            return
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=self.directory, prefix=".recording-")
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self._path(schedule_id))
        finally:
            Path(temp).unlink(missing_ok=True)

    def clear(self, schedule_id: str) -> None:
        self._path(schedule_id).unlink(missing_ok=True)
