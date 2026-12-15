"""Thin EventKit adapter: the only module that touches the framework.

Every method is synchronous and may block (a permission prompt, a fetch),
so callers run them through ``asyncio.to_thread`` with a timeout; the
event loop never waits on EventKit. The store is created per call, on the
calling thread, because ``EKEventStore`` is not documented thread-safe.
"""

import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from importlib import import_module
from threading import Event
from time import monotonic
from typing import Protocol, cast

from maxd.calendar.logic import (
    AccessOutcome,
    AuthorizationState,
    CalendarEvent,
    CalendarKind,
    Deadline,
    Reminder,
    access_error,
    access_outcome,
    authorization_state,
    outcome_error,
)

#: EKEntityType raw values.
_ENTITY = {"calendar": 0, "reminders": 1}
#: How long one adapter call may block its thread, prompt and fetch
#: together under one deadline. The tool layer gives up sooner; this only
#: bounds the thread's life.
_WAIT_SECONDS = 85.0


class CalendarAccessError(RuntimeError):
    """Access is not granted; the message says where the owner grants it."""


class CalendarUnavailable(RuntimeError):
    """EventKit cannot be read here (not macOS, or a fetch failed)."""


class _Date(Protocol):
    def timeIntervalSince1970(self) -> float: ...


class _DateClass(Protocol):
    def dateWithTimeIntervalSince1970_(self, seconds: float) -> _Date: ...


class _CalendarRef(Protocol):
    def title(self) -> str | None: ...


class _Event(Protocol):
    def title(self) -> str | None: ...
    def startDate(self) -> _Date: ...
    def endDate(self) -> _Date: ...
    def isAllDay(self) -> bool: ...
    def location(self) -> str | None: ...
    def calendar(self) -> _CalendarRef | None: ...


class _DateComponents(Protocol):
    def date(self) -> _Date | None: ...


class _ReminderItem(Protocol):
    def title(self) -> str | None: ...
    def dueDateComponents(self) -> _DateComponents | None: ...
    def calendar(self) -> _CalendarRef | None: ...


class _Predicate(Protocol):
    pass


class _Store(Protocol):
    def requestFullAccessToEventsWithCompletion_(
        self, handler: Callable[[bool, object | None], None]
    ) -> None: ...
    def requestFullAccessToRemindersWithCompletion_(
        self, handler: Callable[[bool, object | None], None]
    ) -> None: ...
    def predicateForEventsWithStartDate_endDate_calendars_(
        self, start: _Date, end: _Date, calendars: None
    ) -> _Predicate: ...
    def eventsMatchingPredicate_(self, predicate: _Predicate) -> Sequence[_Event]: ...
    def predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_(
        self, start: None, end: None, calendars: None
    ) -> _Predicate: ...
    def fetchRemindersMatchingPredicate_completion_(
        self, predicate: _Predicate, handler: Callable[[Sequence[_ReminderItem] | None], None]
    ) -> None: ...


class _StoreClass(Protocol):
    def alloc(self) -> "_StoreClass": ...
    def init(self) -> _Store: ...
    def authorizationStatusForEntityType_(self, entity: int) -> int: ...


class _EventKit(Protocol):
    EKEventStore: _StoreClass


class _Foundation(Protocol):
    NSDate: _DateClass


def _eventkit() -> _EventKit:
    if sys.platform != "darwin":
        raise CalendarUnavailable("The Mac calendar is only available on macOS.")
    return cast(_EventKit, import_module("EventKit"))


def authorization(kind: CalendarKind) -> AuthorizationState:
    """The current grant, read without prompting (for the permissions route)."""
    store_class = _eventkit().EKEventStore
    return authorization_state(store_class.authorizationStatusForEntityType_(_ENTITY[kind]))


def request_access(kind: CalendarKind) -> AuthorizationState:
    """Ask for the grant from setup, then report where it stands.

    Only a never-asked grant prompts: a denied one can only change in
    System Settings, and a granted one needs nothing. An unanswered
    prompt reports ``not_asked`` again, never denied.
    """
    state = authorization(kind)
    if state != "not_asked":
        return state
    store = _eventkit().EKEventStore.alloc().init()
    deadline = Deadline.after(monotonic(), _WAIT_SECONDS)
    _request(store, kind, deadline, monotonic)
    return authorization(kind)


def _request(
    store: _Store, kind: CalendarKind, deadline: Deadline, clock: Callable[[], float]
) -> AccessOutcome:
    """Show the system prompt and wait, within ``deadline``, for the answer."""
    done = Event()
    answer: list[bool] = []

    def completion(granted: bool, _error: object | None) -> None:
        answer.append(granted)
        done.set()

    if kind == "calendar":
        store.requestFullAccessToEventsWithCompletion_(completion)
    else:
        store.requestFullAccessToRemindersWithCompletion_(completion)
    if not done.wait(deadline.remaining(clock())):
        return access_outcome(None)
    return access_outcome(answer[0] if answer else None)


class EventKitCalendar:
    """Reads the owner's Calendar and Reminders through EventKit.

    ``clock`` is the monotonic clock the one per-call deadline runs on;
    tests pass their own and move it by hand.
    """

    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self._clock = clock

    def events(self, start: datetime, end: datetime) -> tuple[CalendarEvent, ...]:
        deadline = Deadline.after(self._clock(), _WAIT_SECONDS)
        store = self._granted_store("calendar", deadline)
        if deadline.remaining(self._clock()) <= 0:
            # The fetch itself is synchronous and cannot be interrupted, so
            # the deadline can only refuse to start it late.
            raise CalendarUnavailable("Reading the calendar timed out. Try again.")
        foundation = cast(_Foundation, import_module("Foundation"))
        predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
            foundation.NSDate.dateWithTimeIntervalSince1970_(start.timestamp()),
            foundation.NSDate.dateWithTimeIntervalSince1970_(end.timestamp()),
            None,
        )
        return tuple(_event(item) for item in store.eventsMatchingPredicate_(predicate))

    def reminders(self) -> tuple[Reminder, ...]:
        deadline = Deadline.after(self._clock(), _WAIT_SECONDS)
        store = self._granted_store("reminders", deadline)
        predicate = store.predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_(
            None, None, None
        )
        done = Event()
        fetched: list[Sequence[_ReminderItem] | None] = []

        def completion(items: Sequence[_ReminderItem] | None) -> None:
            fetched.append(items)
            done.set()

        store.fetchRemindersMatchingPredicate_completion_(predicate, completion)
        if not done.wait(deadline.remaining(self._clock())):
            raise CalendarUnavailable("Reading reminders timed out. Try again.")
        if not fetched or fetched[0] is None:
            raise CalendarUnavailable("Reminders could not be read from EventKit.")
        return tuple(_reminder(item) for item in fetched[0])

    def _granted_store(self, kind: CalendarKind, deadline: Deadline) -> _Store:
        """A store with read access, asking once when never asked.

        The request names its own outcome, so the authorization is read
        once, before asking; a prompt left unanswered is reported as
        waiting, never as denied. Denied, restricted and write-only access
        raise the typed error that names the Settings pane; nothing falls
        back to an empty list.
        """
        state = authorization(kind)
        store = _eventkit().EKEventStore.alloc().init()
        if state == "not_asked":
            if error := outcome_error(kind, _request(store, kind, deadline, self._clock)):
                raise CalendarAccessError(error)
        elif state != "granted":
            raise CalendarAccessError(access_error(kind, state))
        return store


def _moment(date: _Date) -> datetime:
    return datetime.fromtimestamp(date.timeIntervalSince1970(), tz=UTC)


def _calendar_title(ref: _CalendarRef | None) -> str:
    return (ref.title() if ref is not None else None) or ""


def _event(item: _Event) -> CalendarEvent:
    return CalendarEvent(
        title=item.title() or "(untitled)",
        start=_moment(item.startDate()),
        end=_moment(item.endDate()),
        all_day=bool(item.isAllDay()),
        calendar=_calendar_title(item.calendar()),
        location=item.location() or None,
    )


def _reminder(item: _ReminderItem) -> Reminder:
    components = item.dueDateComponents()
    date = components.date() if components is not None else None
    return Reminder(
        title=item.title() or "(untitled)",
        due=_moment(date) if date is not None else None,
        list_name=_calendar_title(item.calendar()),
    )
