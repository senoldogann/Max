"""Calendar-only slot calculation. No clock reads, database, or job execution."""

from datetime import UTC, datetime
from importlib import import_module
from typing import Literal, Protocol, cast
from zoneinfo import ZoneInfo


class _Iterator(Protocol):
    def get_next(self, ret_type: type[datetime]) -> datetime: ...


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
            candidate = local.replace(tzinfo=zone, fold=0).astimezone(UTC)
            if candidate <= after:
                continue
            if candidate.astimezone(zone).replace(tzinfo=None) == local:
                return candidate
    except _cron.CroniterBadDateError:
        return None
