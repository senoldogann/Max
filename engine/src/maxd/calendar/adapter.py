"""Thin EventKit adapter: the only module that touches the framework.

Every method is synchronous and may block (a permission prompt, a fetch),
so callers run them through ``asyncio.to_thread`` with a timeout; the
event loop never waits on EventKit. The store is created per call, on the
calling thread, because ``EKEventStore`` is not documented thread-safe.
"""

import sys
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from importlib import import_module
from typing import Protocol, cast

from maxd.calendar.logic import (
    AuthorizationState,
    CalendarEvent,
    CalendarKind,
    Reminder,
    access_error,
    authorization_state,
)

#: EKEntityType raw values.
_ENTITY = {"calendar": 0, "reminders": 1}
#: How long a permission prompt or a reminder fetch may block its thread.
#: The tool layer gives up sooner; this only bounds the thread's life.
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


class EventKitCalendar:
    """Reads the owner's Calendar and Reminders through EventKit."""

    def events(self, start: datetime, end: datetime) -> tuple[CalendarEvent, ...]:
        store = self._granted_store("calendar")
        foundation = cast(_Foundation, import_module("Foundation"))
        predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
            foundation.NSDate.dateWithTimeIntervalSince1970_(start.timestamp()),
            foundation.NSDate.dateWithTimeIntervalSince1970_(end.timestamp()),
            None,
        )
        return tuple(_event(item) for item in store.eventsMatchingPredicate_(predicate))

    def reminders(self) -> tuple[Reminder, ...]:
        store = self._granted_store("reminders")
        predicate = store.predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_(
            None, None, None
        )
        done = threading.Event()
        fetched: list[Sequence[_ReminderItem] | None] = []

        def completion(items: Sequence[_ReminderItem] | None) -> None:
            fetched.append(items)
            done.set()

        store.fetchRemindersMatchingPredicate_completion_(predicate, completion)
        if not done.wait(_WAIT_SECONDS) or not fetched or fetched[0] is None:
            raise CalendarUnavailable("Reminders could not be read from EventKit.")
        return tuple(_reminder(item) for item in fetched[0])

    def _granted_store(self, kind: CalendarKind) -> _Store:
        """A store with read access, asking once when never asked.

        Denied, restricted and write-only access raise the typed error that
        names the Settings pane; nothing falls back to an empty list.
        """
        state = authorization(kind)
        store = _eventkit().EKEventStore.alloc().init()
        if state == "not_asked":
            state = "granted" if self._request(store, kind) else authorization(kind)
        if state != "granted":
            raise CalendarAccessError(access_error(kind, state))
        return store

    def _request(self, store: _Store, kind: CalendarKind) -> bool:
        """Show the system prompt and wait for the owner's answer."""
        done = threading.Event()
        answer: list[bool] = []

        def completion(granted: bool, _error: object | None) -> None:
            answer.append(granted)
            done.set()

        if kind == "calendar":
            store.requestFullAccessToEventsWithCompletion_(completion)
        else:
            store.requestFullAccessToRemindersWithCompletion_(completion)
        return done.wait(_WAIT_SECONDS) and bool(answer and answer[0])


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
