"""Pure logic for the Mac calendar tools: parsing, formatting, access states.

Everything here is a pure function over plain values, so it is unit-tested
without a Mac. The EventKit calls live in ``maxd.calendar.adapter``.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import Literal

type CalendarKind = Literal["calendar", "reminders"]
type AuthorizationState = Literal["granted", "denied", "not_asked", "restricted", "write_only"]
#: What one access request ended in. ``unanswered`` is the prompt still
#: waiting on the Mac when the deadline ran out; it is not a refusal.
type AccessOutcome = Literal["granted", "refused", "unanswered"]
#: The authorization states that cannot read and were never just asked about;
#: the only states ``access_error`` may be asked to explain.
type BlockedState = Literal["denied", "restricted", "write_only"]

#: A range wider than this is a mistake, not a question; EventKit would
#: happily expand a year of recurrences into thousands of rows.
MAX_RANGE_DAYS = 366
#: Rows one result may carry; the rest are counted, not shown.
MAX_ROWS = 200
#: A title, location, calendar or list name longer than this is a dictation
#: accident, not a name; EventKit would accept it and the owner would hunt it.
MAX_TEXT_CHARS = 200
#: How long an event lasts when the owner gave a start but no end: "at 3" is
#: still a one-hour appointment, and an all-day event covers its whole day.
DEFAULT_EVENT_MINUTES = 60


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


@dataclass(frozen=True, slots=True)
class EventPlan:
    """One event Max is about to add, resolved to plain values.

    ``calendar`` is the name the owner gave, matched case-insensitively;
    empty means the Mac's default calendar for new events.
    """

    title: str
    start: datetime
    end: datetime
    all_day: bool
    location: str | None
    calendar: str


@dataclass(frozen=True, slots=True)
class ReminderPlan:
    """One reminder Max is about to add; ``list_name`` empty means the default."""

    title: str
    due: datetime | None
    list_name: str


@dataclass(frozen=True, slots=True)
class CreatedEvent:
    """What EventKit saved, and the identifier the Mac tests remove it by."""

    identifier: str
    event: CalendarEvent


@dataclass(frozen=True, slots=True)
class CreatedReminder:
    identifier: str
    reminder: Reminder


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


def plan_event(
    title: str,
    start_text: str,
    end_text: str,
    all_day: bool,
    location: str,
    calendar: str,
    zone: tzinfo,
) -> EventPlan:
    """The validated plan behind ``calendar_create_event``.

    A bare date is local midnight and a naive datetime is read in ``zone``,
    exactly as the read tools read their window, so "Thursday at 3" resolves
    to the owner's own wall clock. With no end, a timed event lasts
    ``DEFAULT_EVENT_MINUTES`` and an all-day one covers its day.
    """
    cleaned = _title(title, "calendar_create_event")
    start = _parse_moment(start_text, zone, "start")
    end = (
        _default_end(start, all_day)
        if not end_text.strip()
        else _parse_moment(end_text, zone, "end")
    )
    if end <= start:
        raise ValueError("end must be after start.")
    if end - start > timedelta(days=MAX_RANGE_DAYS):
        raise ValueError(f"That event is over {MAX_RANGE_DAYS} days; give a shorter one.")
    return EventPlan(
        title=cleaned,
        start=start,
        end=end,
        all_day=all_day,
        location=_optional(location, "location"),
        calendar=_optional(calendar, "calendar name") or "",
    )


def plan_reminder(title: str, due_text: str, list_name: str, zone: tzinfo) -> ReminderPlan:
    """The validated plan behind ``reminders_create``; no due date is allowed."""
    cleaned = _title(title, "reminders_create")
    due = None if not due_text.strip() else _parse_moment(due_text, zone, "due")
    return ReminderPlan(
        title=cleaned,
        due=due,
        list_name=_optional(list_name, "list name") or "",
    )


def _default_end(start: datetime, all_day: bool) -> datetime:
    return start + (timedelta(days=1) if all_day else timedelta(minutes=DEFAULT_EVENT_MINUTES))


def _title(text: str, tool: str) -> str:
    cleaned = text.strip()
    if not cleaned:
        raise ValueError(f"{tool} needs a nonempty title, like Dentist.")
    return _bounded(cleaned, "title")


def _optional(text: str, field: str) -> str | None:
    cleaned = text.strip()
    return _bounded(cleaned, field) if cleaned else None


def _bounded(text: str, field: str) -> str:
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError(f"The {field} is over {MAX_TEXT_CHARS} characters; shorten it.")
    return text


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


def access_outcome(answer: bool | None) -> AccessOutcome:
    """Name a finished access request: ``None`` is no answer by the deadline."""
    if answer is None:
        return "unanswered"
    return "granted" if answer else "refused"


def outcome_error(kind: CalendarKind, outcome: AccessOutcome) -> str | None:
    """Why ``outcome`` cannot read ``kind``, or ``None`` when it can.

    An unanswered prompt names itself: the owner has not refused, so the
    message must not send them to the Settings pane as if they had.
    """
    if outcome == "granted":
        return None
    if outcome == "unanswered":
        label = "Calendar" if kind == "calendar" else "Reminders"
        return (
            f"The {label} access prompt is still waiting for an answer on the Mac. "
            "Answer it there, then try again."
        )
    return access_error(kind, "denied")


@dataclass(frozen=True, slots=True)
class Deadline:
    """One moment a whole adapter call must finish by, on a monotonic clock.

    Created once per call and shared by the prompt wait and the fetch wait,
    so neither stage can mint itself a fresh budget.
    """

    at: float

    @classmethod
    def after(cls, now: float, seconds: float) -> "Deadline":
        return cls(now + seconds)

    def remaining(self, now: float) -> float:
        """Seconds left at ``now``, never negative."""
        return max(0.0, self.at - now)


def access_error(kind: CalendarKind, state: BlockedState) -> str:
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


def moment_text(start: datetime, end: datetime, all_day: bool, zone: tzinfo) -> str:
    """One start and end in the owner's zone, as a result row or a card says it.

    The same words on the approval card and in the tool's result, so what the
    owner approved reads back identically after the write.
    """
    local_start = start.astimezone(zone)
    local_end = end.astimezone(zone)
    if all_day:
        return _all_day_text(local_start, local_end)
    if local_start.date() == local_end.date():
        return f"{local_start:%Y-%m-%d %H:%M}-{local_end:%H:%M}"
    return f"{local_start:%Y-%m-%d %H:%M} to {local_end:%Y-%m-%d %H:%M}"


def due_text(due: datetime, zone: tzinfo) -> str:
    """One due date in the owner's zone, for the card and the result."""
    return f"{due.astimezone(zone):%Y-%m-%d %H:%M}"


def _event_line(event: CalendarEvent, zone: tzinfo) -> str:
    when = moment_text(event.start, event.end, event.all_day, zone)
    line = f"- {when} {event.title} ({event.calendar})"
    if event.location:
        line += f" @ {event.location}"
    return line


def _all_day_text(start: datetime, end: datetime) -> str:
    """An all-day span by its first and last day, both in the owner's zone.

    EventKit ends an all-day event at the last day's 23:59:59 or the next
    midnight, so the days covered are the wall-clock span rounded up; a
    three-day absence names its last day instead of reading as one day.
    """
    days = max(1, -(-(end - start) // timedelta(days=1)))
    last_day = start.date() + timedelta(days=days - 1)
    if last_day > start.date():
        return f"{start:%Y-%m-%d} to {last_day:%Y-%m-%d} all day"
    return f"{start:%Y-%m-%d} all day"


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
        line += f", due {due_text(reminder.due, zone)}"
        if reminder.due < now:
            line += " (overdue)"
    return line
