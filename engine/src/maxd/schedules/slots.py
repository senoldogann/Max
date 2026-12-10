"""Calendar-only slot calculation. No clock reads, database, or job execution."""

from datetime import UTC, datetime, timedelta
from importlib import import_module
from typing import Literal, Protocol, cast
from zoneinfo import ZoneInfo


class _Iterator(Protocol):
    def get_next(self, ret_type: type[datetime]) -> datetime: ...
    def get_prev(self, ret_type: type[datetime]) -> datetime: ...


class _Cron(Protocol):
    def is_valid(self, expression: str, *, strict: bool) -> bool: ...
    def __call__(
        self, expression: str, start: datetime, *, max_years_between_matches: int
    ) -> _Iterator: ...


class _CronModule(Protocol):
    croniter: _Cron
    CroniterBadDateError: type[ValueError]


_cron = cast(_CronModule, import_module("croniter"))


class SlotSpec(Protocol):
    @property
    def kind(self) -> Literal["cron", "once"]: ...
    @property
    def run_at(self) -> datetime | None: ...
    @property
    def timezone(self) -> str: ...
    @property
    def cron(self) -> str | None: ...
    @property
    def enabled(self) -> bool: ...


def valid_cron(expression: str) -> bool:
    """Five fields only; reject random/hash expressions and impossible dates."""
    fields = expression.split()
    if len(fields) != 5 or any(char not in "0123456789*/,-" for field in fields for char in field):
        return False
    return _cron.croniter.is_valid(" ".join(fields), strict=True)


def next_slot(schedule: SlotSpec, after: datetime) -> datetime | None:
    """Return the next UTC instant strictly after an aware datetime.

    Calendar matches are computed in local wall time. Nonexistent minutes are
    skipped and repeated minutes use their earlier occurrence only.
    """
    if after.utcoffset() is None:
        raise ValueError("The reference time must have a UTC offset.")
    if not schedule.enabled:
        return None
    after = after.astimezone(UTC)
    if schedule.kind == "once":
        when = schedule.run_at
        return when.astimezone(UTC) if when is not None and when > after else None
    assert schedule.cron is not None  # validated when created, updated, or read
    zone = ZoneInfo(schedule.timezone)
    wall = after.astimezone(zone).replace(tzinfo=None)
    # Eight years reaches the next leap day even across a skipped century leap year.
    matches = _cron.croniter(schedule.cron, wall, max_years_between_matches=8)
    try:
        while True:
            local = matches.get_next(datetime)
            candidate = _first_utc(local, zone)
            if candidate is not None and candidate > after:
                return candidate
    except _cron.CroniterBadDateError:
        return None


def _first_utc(local: datetime, zone: ZoneInfo) -> datetime | None:
    candidate = local.replace(tzinfo=zone, fold=0).astimezone(UTC)
    return candidate if candidate.astimezone(zone).replace(tzinfo=None) == local else None


def latest_slot(schedule: SlotSpec, now: datetime) -> datetime | None:
    """Return the most recent UTC slot at or before now, using next_slot's DST rule."""
    if now.utcoffset() is None:
        raise ValueError("The reference time must have a UTC offset.")
    if not schedule.enabled:
        return None
    now = now.astimezone(UTC)
    if schedule.kind == "once":
        when = schedule.run_at
        return when.astimezone(UTC) if when is not None and when <= now else None
    assert schedule.cron is not None
    zone = ZoneInfo(schedule.timezone)
    zoned = now.astimezone(zone)
    wall = zoned.replace(tzinfo=None, second=0, microsecond=0)
    if zoned.fold:
        # During the second occurrence higher wall minutes can already have
        # happened in the first occurrence; start the search above them.
        first, second = zoned.replace(fold=0).utcoffset(), zoned.utcoffset()
        if first is not None and second is not None:
            wall += first - second
    matches = _cron.croniter(
        schedule.cron, wall + timedelta(minutes=1), max_years_between_matches=8
    )
    try:
        while True:
            candidate = _first_utc(matches.get_prev(datetime), zone)
            if candidate is not None and candidate <= now:
                return candidate
    except _cron.CroniterBadDateError:
        return None
