"""Keep one private aggregate report on the existing scheduler heartbeat."""

import asyncio
import json
import logging
import os
import sqlite3
import stat
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from maxd.agent.local_time import LocalTimeUnavailable
from maxd.claude_updates import ClaudeUpdateStatus
from maxd.erase_gate import EraseGate
from maxd.erase_generation import ERASE_GENERATION
from maxd.health_report import read_health_report, report_values
from maxd.private_data import private_directory
from maxd.settings import Settings

type HealthUpdateProbe = Callable[[], Awaitable[ClaudeUpdateStatus]]

HEALTH_REPORT_DIR = "health"
#: Erase takes this lock before deleting the store rows and the report.
HEALTH_REPORT_LOCK = Lock()
_NIGHT_HOUR = 3
_RETRY = timedelta(minutes=15)
_MAX_MARKER_BYTES = 4096
_LOG = logging.getLogger(__name__)


def _recorded_day(path: Path) -> date | None:
    """Get the date from the same atomic record as the report, never a separate marker."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError("the health report must be a regular single-link file")
        raw = file.read(_MAX_MARKER_BYTES + 1)
    if len(raw) > _MAX_MARKER_BYTES:
        return None
    try:
        value: object = json.loads(raw)
        day = cast(dict[str, object], value).get("local_day") if isinstance(value, dict) else None
        return date.fromisoformat(day) if isinstance(day, str) else None
    except (ValueError, UnicodeError):
        return None


def _replace_report(path: Path, payload: str) -> None:
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".health-", suffix=".tmp")
    scratch = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            _ = file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        os.replace(scratch, path)
    finally:
        scratch.unlink(missing_ok=True)


def _existing_report(settings: Settings, day: date) -> bool:
    root = settings.data_dir / HEALTH_REPORT_DIR
    if root.is_symlink():
        raise OSError("the health report directory must not be a symlink")
    previous = _recorded_day(root / "latest.json")
    return previous is not None and previous >= day


def write_due_report(
    settings: Settings,
    day: date,
    now: datetime,
    epoch: int,
    versions: ClaudeUpdateStatus | None = None,
) -> bool:
    """Save a fresh snapshot or recognize today's record; skip a stale erase epoch."""
    with HEALTH_REPORT_LOCK:
        if ERASE_GENERATION.moved_since(epoch):
            return False
        root = settings.data_dir / HEALTH_REPORT_DIR
        private_directory(root, "health report")
        path = root / "latest.json"
        previous = _recorded_day(path)
        if previous is not None and previous >= day:
            return True
        report = replace(read_health_report(settings.database_path, now), claude_code=versions)
        payload = {"local_day": day.isoformat(), **report_values(report)}
        _replace_report(path, json.dumps(payload, indent=2) + "\n")
        return True


class NightlyHealth:
    def __init__(
        self,
        settings: Settings,
        erase_gate: EraseGate,
        zone: Callable[[], str],
        updates: HealthUpdateProbe | None = None,
    ) -> None:
        self._settings = settings
        self._erase_gate = erase_gate
        self._zone = zone
        self._updates = updates
        self._spent_day: date | None = None
        self._erase_epoch = ERASE_GENERATION.current()
        self._retry_at: datetime | None = None

    async def check(self, now: datetime) -> None:
        """Publish after 03:00 local, at most once that day, without waking the Mac."""
        if self._erase_gate.up or (self._retry_at is not None and now < self._retry_at):
            return
        try:
            local = now.astimezone(ZoneInfo(self._zone()))
            day = local.date()
            epoch = ERASE_GENERATION.current()
            if epoch != self._erase_epoch:
                # A settled erase must not be followed by a same-day rewrite.
                self._erase_epoch = epoch
                self._spent_day = day
                self._retry_at = None
            if local.hour < _NIGHT_HOUR or (self._spent_day is not None and self._spent_day >= day):
                return
            if await asyncio.to_thread(_existing_report, self._settings, day):
                self._spent_day = day
                return
            if self._erase_gate.up or ERASE_GENERATION.moved_since(epoch):
                return
            versions = await self._updates() if self._updates is not None else None
            if self._erase_gate.up:
                return
            if await asyncio.to_thread(write_due_report, self._settings, day, now, epoch, versions):
                self._spent_day = day
                self._retry_at = None
        except (OSError, sqlite3.Error, LocalTimeUnavailable, ZoneInfoNotFoundError) as error:
            self._retry_at = now + _RETRY
            _LOG.warning("nightly_health_failed", extra={"error_type": type(error).__name__})
