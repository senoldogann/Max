"""Schedule limits and the failure rule, as pure functions and constants."""

from datetime import date, timedelta
from itertools import pairwise

from maxd.schedules.slots import valid_cron

#: A cron's slots stay at least this far apart, so a schedule cannot
#: fire every minute and burn the provider window unattended.
MIN_SCHEDULE_GAP_MINUTES = 15
#: How many schedules may be on at once; a 21st enabled one is refused.
MAX_ENABLED_SCHEDULES = 20
#: How many active schedules the agent may have created; one more is refused.
#: Below MAX_ENABLED_SCHEDULES, so the agent never fills the owner's room.
MAX_AGENT_SCHEDULES = 10
#: Consecutive failures after which a schedule switches itself off.
MAX_CONSECUTIVE_SCHEDULE_FAILURES = 10

#: Error codes that never count toward the failure rule: a used-up
#: usage window (`quota`/`reset`) already pushes once per window, and
#: account or network state (`auth`/`entitlement`/`transient`) is not
#: the schedule's fault either; an owner stop, or a hold the owner kept
#: past its ceiling (task 597), is not a failure.
_UNCOUNTED_FAILURE_CODES = frozenset(
    {
        "quota",
        "reset",
        "auth",
        "entitlement",
        "transient",
        "interrupted",
        "too_late",
        "owner_hold_expired",
    }
)


def counts_toward_schedule_failure(code: str) -> bool:
    """Whether a scheduled run ending in ``code`` feeds the counter.

    Desktop-readiness start failures are excluded by the caller: they
    already push once per cause, and a sleeping Mac must not switch
    a schedule off.
    """
    return code not in _UNCOUNTED_FAILURE_CODES


def _cron_field_values(field: str, low: int, high: int) -> set[int]:
    """The values one valid cron field selects, ``low`` to ``high``."""
    values: set[int] = set()
    for item in field.split(","):
        base, _, step_text = item.partition("/")
        step = int(step_text) if step_text else 1
        if base == "*":
            start, end = low, high
        elif "-" in base:
            start_text, _, end_text = base.partition("-")
            start, end = int(start_text), int(end_text)
        else:
            start = int(base)
            end = high if step_text else start
        values.update(range(start, end + 1, step))
    return values


def _has_adjacent_matching_dates(
    months: set[int],
    days: set[int],
    days_restricted: bool,
    weekdays: set[int],
    weekdays_restricted: bool,
) -> bool:
    """Whether two neighbouring calendar dates can both match.

    Scans one 400-year Gregorian cycle, the calendar's full period,
    so a February 29 that only lines up with a weekday decades away
    still counts. It runs only when a day's last and first slots are
    closer than the floor across midnight, and stops at the first
    adjacent pair, which most crons reach in the first days.
    """

    def matches(day: date) -> bool:
        if day.month not in months:
            return False
        if days_restricted and weekdays_restricted:
            # Cron's rule: both restricted means either may match.
            return day.day in days or (day.weekday() + 1) % 7 in weekdays
        if days_restricted:
            return day.day in days
        if weekdays_restricted:
            return (day.weekday() + 1) % 7 in weekdays
        return True

    previous = False
    day = date(2000, 1, 1)
    last = date(2399, 12, 31)
    while day <= last:
        current = matches(day)
        if current and previous:
            return True
        previous = current
        day += timedelta(days=1)
    return False


def cron_respects_min_gap(expression: str) -> bool:
    """Whether a cron's wall-clock slots stay 15 minutes apart.

    Pure: no clock, zone or store, so the ideas flow applies the same
    floor to a proposed cron as a saved schedule gets. An invalid
    expression does not respect the gap. Slots are wall-clock, so a
    spring-forward morning can still compress one pair; the floor
    stops a schedule firing every minute, not that one-off.
    """
    if not valid_cron(expression):
        return False
    minute, hour, day, month, weekday = expression.split()
    minutes = sorted(
        hour_value * 60 + minute_value
        for hour_value in _cron_field_values(hour, 0, 23)
        for minute_value in _cron_field_values(minute, 0, 59)
    )
    if any(later - earlier < MIN_SCHEDULE_GAP_MINUTES for earlier, later in pairwise(minutes)):
        return False
    if 24 * 60 - minutes[-1] + minutes[0] >= MIN_SCHEDULE_GAP_MINUTES:
        return True
    # Only neighbouring matching dates can bring the day's last slot
    # within the floor of the next day's first; two or more days
    # apart is always over a day of clearance.
    weekdays = {value % 7 for value in _cron_field_values(weekday, 0, 7)}
    return not _has_adjacent_matching_dates(
        _cron_field_values(month, 1, 12),
        _cron_field_values(day, 1, 31),
        day != "*",
        weekdays,
        weekday != "*",
    )
