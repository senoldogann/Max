"""Thin EventKit adapter: the only module that touches the framework.

Every method is synchronous and may block (a permission prompt, a fetch, a
save), so callers run them through ``asyncio.to_thread`` with a timeout; the
event loop never waits on EventKit. The store is created per call, on the
calling thread, because ``EKEventStore`` is not documented thread-safe.

Reads came with task 286, writes with task 441: an event or a reminder is
built, saved, and read back through the same field readers, so the tool
reports what EventKit holds rather than what it was asked for.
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
    CreatedEvent,
    CreatedReminder,
    Deadline,
    EventPlan,
    Reminder,
    ReminderPlan,
    access_error,
    access_outcome,
    authorization_state,
    outcome_error,
)

#: EKEntityType raw values.
_ENTITY = {"calendar": 0, "reminders": 1}
#: What each entity type is called in a message the model can act on.
_NOUN = {"calendar": "calendar", "reminders": "reminder list"}
#: How long one adapter call may block its thread, prompt and fetch
#: together under one deadline. The tool layer gives up sooner; this only
#: bounds the thread's life.
_WAIT_SECONDS = 85.0


class CalendarAccessError(RuntimeError):
    """Access is not granted; the message says where the owner grants it."""


class CalendarUnavailable(RuntimeError):
    """EventKit cannot be used here (not macOS, or a fetch or a save failed)."""


class CalendarTargetMissing(RuntimeError):
    """No calendar or list carries the name Max was given; nothing was written."""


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


class _WritableEvent(_Event, Protocol):
    def setTitle_(self, title: str | None) -> None: ...
    def setStartDate_(self, date: _Date) -> None: ...
    def setEndDate_(self, date: _Date) -> None: ...
    def setAllDay_(self, flag: bool) -> None: ...
    def setLocation_(self, location: str | None) -> None: ...
    def setCalendar_(self, calendar: _CalendarRef | None) -> None: ...
    def calendarItemIdentifier(self) -> str: ...


class _WritableReminder(_ReminderItem, Protocol):
    def setTitle_(self, title: str | None) -> None: ...
    def setDueDateComponents_(self, components: _DateComponents | None) -> None: ...
    def setCalendar_(self, calendar: _CalendarRef | None) -> None: ...
    def calendarItemIdentifier(self) -> str: ...


class _CalendarItem(Protocol):
    """A saved event or reminder as the store hands it back for removal."""

    def calendarItemIdentifier(self) -> str: ...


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
    def calendarsForEntityType_(self, entity: int) -> Sequence[_CalendarRef]: ...
    def defaultCalendarForNewEvents(self) -> _CalendarRef | None: ...
    def defaultCalendarForNewReminders(self) -> _CalendarRef | None: ...
    def saveEvent_span_error_(
        self, event: _WritableEvent, span: int, error: None
    ) -> tuple[bool, object]: ...
    def saveReminder_commit_error_(
        self, reminder: _WritableReminder, commit: bool, error: None
    ) -> tuple[bool, object]: ...
    def calendarItemWithIdentifier_(self, identifier: str) -> _CalendarItem | None: ...
    def removeEvent_span_error_(
        self, event: _CalendarItem, span: int, error: None
    ) -> tuple[bool, object]: ...
    def removeReminder_commit_error_(
        self, reminder: _CalendarItem, commit: bool, error: None
    ) -> tuple[bool, object]: ...


class _StoreClass(Protocol):
    def alloc(self) -> "_StoreClass": ...
    def init(self) -> _Store: ...
    def authorizationStatusForEntityType_(self, entity: int) -> int: ...


class _EventClass(Protocol):
    def eventWithEventStore_(self, store: _Store) -> _WritableEvent: ...


class _ReminderClass(Protocol):
    def reminderWithEventStore_(self, store: _Store) -> _WritableReminder: ...


class _EventKit(Protocol):
    EKEventStore: _StoreClass
    EKEvent: _EventClass
    EKReminder: _ReminderClass
    EKSpanThisEvent: int


class _NSCalendar(Protocol):
    def components_fromDate_(self, units: int, date: _Date) -> _DateComponents: ...


class _NSCalendarClass(Protocol):
    def currentCalendar(self) -> _NSCalendar: ...


class _Foundation(Protocol):
    NSDate: _DateClass
    NSCalendar: _NSCalendarClass
    NSCalendarUnitYear: int
    NSCalendarUnitMonth: int
    NSCalendarUnitDay: int
    NSCalendarUnitHour: int
    NSCalendarUnitMinute: int


def _eventkit() -> _EventKit:
    if sys.platform != "darwin":
        raise CalendarUnavailable("The Mac calendar is only available on macOS.")
    return cast(_EventKit, import_module("EventKit"))


def authorization(kind: CalendarKind) -> AuthorizationState:
    """The current grant, read without prompting (for the permissions route)."""
    store_class = _eventkit().EKEventStore
    return authorization_state(store_class.authorizationStatusForEntityType_(_ENTITY[kind]))


class EventKitCalendar:
    """Reads the owner's Calendar and Reminders, and adds to them, through EventKit.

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
        predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
            _nsdate(start),
            _nsdate(end),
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

    def create_event(self, plan: EventPlan) -> CreatedEvent:
        """Add one event, then report what EventKit saved."""
        store = self._granted_store("calendar", Deadline.after(self._clock(), _WAIT_SECONDS))
        module = _eventkit()
        event = module.EKEvent.eventWithEventStore_(store)
        event.setTitle_(plan.title)
        event.setStartDate_(_nsdate(plan.start))
        event.setEndDate_(_nsdate(plan.end))
        event.setAllDay_(plan.all_day)
        if plan.location is not None:
            event.setLocation_(plan.location)
        event.setCalendar_(_choosing_calendar(store, "calendar", plan.calendar))
        _saved(store.saveEvent_span_error_(event, module.EKSpanThisEvent, None), "event")
        return CreatedEvent(event.calendarItemIdentifier(), _event(event))

    def create_reminder(self, plan: ReminderPlan) -> CreatedReminder:
        """Add one reminder, with its due date when one was given."""
        store = self._granted_store("reminders", Deadline.after(self._clock(), _WAIT_SECONDS))
        module = _eventkit()
        reminder = module.EKReminder.reminderWithEventStore_(store)
        reminder.setTitle_(plan.title)
        reminder.setCalendar_(_choosing_calendar(store, "reminders", plan.list_name))
        if plan.due is not None:
            reminder.setDueDateComponents_(_components(plan.due))
        _saved(store.saveReminder_commit_error_(reminder, True, None), "reminder")
        return CreatedReminder(reminder.calendarItemIdentifier(), _reminder(reminder))

    def remove(self, kind: CalendarKind, identifier: str) -> bool:
        """Remove one saved item; the Mac tests clean up what they created.

        A delete tool is a later task: it needs the owner's delete category,
        a card of its own, and a way to pick the right event among recurring
        ones, none of which belongs in a test's cleanup path.
        """
        store = self._granted_store(kind, Deadline.after(self._clock(), _WAIT_SECONDS))
        module = _eventkit()
        item = store.calendarItemWithIdentifier_(identifier)
        if item is None:
            return False
        if kind == "calendar":
            removed, _ = store.removeEvent_span_error_(item, module.EKSpanThisEvent, None)
        else:
            removed, _ = store.removeReminder_commit_error_(item, True, None)
        return bool(removed)

    def _granted_store(self, kind: CalendarKind, deadline: Deadline) -> _Store:
        """A store with access, asking once when never asked.

        The request names its own outcome, so the authorization is read
        once, before asking; a prompt left unanswered is reported as
        waiting, never as denied. Denied, restricted and write-only access
        raise the typed error that names the Settings pane; nothing falls
        back to an empty list or to a write nobody sees.
        """
        state = authorization(kind)
        store = _eventkit().EKEventStore.alloc().init()
        if state == "not_asked":
            if error := outcome_error(kind, self._request(store, kind, deadline)):
                raise CalendarAccessError(error)
        elif state != "granted":
            raise CalendarAccessError(access_error(kind, state))
        return store

    def _request(self, store: _Store, kind: CalendarKind, deadline: Deadline) -> AccessOutcome:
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
        if not done.wait(deadline.remaining(self._clock())):
            return access_outcome(None)
        return access_outcome(answer[0] if answer else None)


def _moment(date: _Date) -> datetime:
    return datetime.fromtimestamp(date.timeIntervalSince1970(), tz=UTC)


def _nsdate(moment: datetime) -> _Date:
    foundation = cast(_Foundation, import_module("Foundation"))
    return foundation.NSDate.dateWithTimeIntervalSince1970_(moment.timestamp())


def _components(moment: datetime) -> _DateComponents:
    """The moment as year, month, day, hour and minute in the Mac's own zone.

    EventKit stores a reminder's due date as components, which is what the
    owner reads in Reminders; the current calendar of the Mac answers with
    the owner's zone, and daylight saving at that date.
    """
    foundation = cast(_Foundation, import_module("Foundation"))
    units = (
        foundation.NSCalendarUnitYear
        | foundation.NSCalendarUnitMonth
        | foundation.NSCalendarUnitDay
        | foundation.NSCalendarUnitHour
        | foundation.NSCalendarUnitMinute
    )
    return foundation.NSCalendar.currentCalendar().components_fromDate_(units, _nsdate(moment))


def _choosing_calendar(store: _Store, kind: CalendarKind, wanted: str) -> _CalendarRef:
    """The calendar or list to write into, by the owner's name or the default.

    A name that matches nothing raises instead of silently landing in the
    default: the owner said "my Work calendar", and a card approved for that
    name must not write into Personal.
    """
    if not wanted:
        chosen = (
            store.defaultCalendarForNewEvents()
            if kind == "calendar"
            else store.defaultCalendarForNewReminders()
        )
        if chosen is None:
            raise CalendarUnavailable(
                f"This Mac has no default {_NOUN[kind]} Max can add to. "
                "Give calendar_create_event or reminders_create a calendar or list name."
            )
        return chosen
    key = wanted.casefold()
    for candidate in store.calendarsForEntityType_(_ENTITY[kind]):
        if (candidate.title() or "").casefold() == key:
            return candidate
    raise CalendarTargetMissing(
        f'This Mac has no {_NOUN[kind]} named "{wanted}", so nothing was written. '
        f"Ask the owner which {_NOUN[kind]} to use."
    )


def _saved(outcome: tuple[bool, object], kind: str) -> None:
    """EventKit's answer to a save; a refused save carries its own reason."""
    saved, error = outcome
    if saved:
        return
    reason = str(error) if error is not None else "EventKit refused the change."
    raise CalendarUnavailable(f"Max could not save the {kind}: {reason}")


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
