"""Pure logic for the Mac calendar tools: parsing, formatting, access states.

Everything here is a pure function over plain values, so it is unit-tested
without a Mac. The EventKit calls live in ``maxd.calendar.adapter``.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import Literal

type CalendarKind = Literal["calendar", "reminders"]
type AuthorizationState = Literal["granted", "denied", "not_asked", "restricted", "write_only"]

#: A range wider than this is a mistake, not a question; EventKit would
#: happily expand a year of recurrences into thousands of rows.
MAX_RANGE_DAYS = 366
#: Rows one result may carry; the rest are counted, not shown.
MAX_ROWS = 200


@dataclass(frozen=True, slots=True)
class CalendarEvent:
    title: str
    start: datetime
    end: datetime
    all_day: bool
    calendar: str
    location: str | None


@dataclass(frozen=True, slots=True)
class Reminder:
    title: str
    due: datetime | None
    list_name: str


def parse_range(from_text: str, to_text: str, zone: tzinfo) -> tuple[datetime, datetime]:
    """The ``from``/``to`` arguments as aware datetimes.

    Each is an ISO date (``2026-12-12``, read as local midnight) or an ISO
    datetime; a naive datetime is read in ``zone``, the owner's local zone.
    Raises ``ValueError`` with a message the model can act on.
    """
    start = _parse_moment(from_text, zone, "from")
    end = _parse_moment(to_text, zone, "to")
    if end <= start:
        raise ValueError("to must be after from.")
    if end - start > timedelta(days=MAX_RANGE_DAYS):
        raise ValueError(f"That range is over {MAX_RANGE_DAYS} days; ask for a shorter one.")
    return start, end


def _parse_moment(text: str, zone: tzinfo, field: str) -> datetime:
    cleaned = text.strip()
    try:
        moment = datetime.fromisoformat(cleaned)
    except ValueError:
        raise ValueError(
            f"{field} must be an ISO date or datetime, like 2026-12-12 or "
            f"2026-12-12T09:00; got {text!r}."
        ) from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=zone)
    return moment


def authorization_state(status: int) -> AuthorizationState:
    """Map an ``EKAuthorizationStatus`` raw value to a named state.

    0 not determined, 1 restricted, 2 denied, 3 authorized (full access on
    macOS 14 and later), 4 write-only, 5 full access. Write-only cannot
    read, so it is its own state and never counts as granted.
    """
    match status:
        case 0:
            return "not_asked"
        case 1:
            return "restricted"
        case 3 | 5:
            return "granted"
        case 4:
            return "write_only"
        case _:
            return "denied"


def access_error(kind: CalendarKind, state: AuthorizationState) -> str:
    """What the owner must do before Max can read ``kind``; never silent."""
    label, pane = ("Calendar", "Calendars") if kind == "calendar" else ("Reminders", "Reminders")
    where = f"System Settings → Privacy & Security → {pane}, for MaxAgent"
    if state == "restricted":
        return f"Access to {label} is restricted on this Mac, so Max cannot read it."
    if state == "write_only":
        return f"MaxAgent may only add to {label}, not read it. Give it full access in {where}."
    return f"Max does not have access to {label}. Allow it in {where}."


def format_events(events: tuple[CalendarEvent, ...], zone: tzinfo) -> str:
    """Events oldest first, one line each, in the owner's zone."""
    if not events:
        return "No events in that range."
    ordered = sorted(events, key=lambda event: (event.start, event.end, event.title))
    lines = [_event_line(event, zone) for event in ordered[:MAX_ROWS]]
    if len(ordered) > MAX_ROWS:
        lines.append(f"… and {len(ordered) - MAX_ROWS} more events in that range.")
    return "\n".join(lines)


def _event_line(event: CalendarEvent, zone: tzinfo) -> str:
    start = event.start.astimezone(zone)
    end = event.end.astimezone(zone)
    if event.all_day:
        when = f"{start:%Y-%m-%d} all day"
    elif start.date() == end.date():
        when = f"{start:%Y-%m-%d %H:%M}-{end:%H:%M}"
    else:
        when = f"{start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M}"
    line = f"- {when} {event.title} ({event.calendar})"
    if event.location:
        line += f" @ {event.location}"
    return line


def format_reminders(reminders: tuple[Reminder, ...], now: datetime, zone: tzinfo) -> str:
    """Open reminders, soonest due first; undated ones last."""
    if not reminders:
        return "No open reminders."
    ordered = sorted(
        reminders,
        key=lambda reminder: (reminder.due is None, reminder.due or now, reminder.title),
    )
    lines = [_reminder_line(reminder, now, zone) for reminder in ordered[:MAX_ROWS]]
    if len(ordered) > MAX_ROWS:
        lines.append(f"… and {len(ordered) - MAX_ROWS} more open reminders.")
    return "\n".join(lines)


def _reminder_line(reminder: Reminder, now: datetime, zone: tzinfo) -> str:
    line = f"- {reminder.title} ({reminder.list_name})"
    if reminder.due is not None:
        line += f", due {reminder.due.astimezone(zone):%Y-%m-%d %H:%M}"
        if reminder.due < now:
            line += " (overdue)"
    return line
