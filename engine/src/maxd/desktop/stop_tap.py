"""Recognize the owner's emergency stop without retaining keyboard events.

Adapted from Freefall (github.com/walidboulanouar/freefall, commit 98e1c32), MIT License;
see maxd/LICENSE-freefall.txt.
"""

import logging
from collections.abc import Callable, Generator
from contextlib import contextmanager
from importlib import import_module
from time import monotonic
from typing import Final, Literal, Protocol, cast

MAX_INPUT_TAG: Final = 0x4D41585F494E5054
_ESCAPE = 53
# Core Graphics' standard modifier bits, not its unrelated event flags.
_MODIFIERS = 0x00FF0000


class KeyFields(Protocol):
    kCGKeyboardEventKeycode: int
    kCGKeyboardEventAutorepeat: int
    kCGEventSourceUserData: int

    def CGEventGetIntegerValueField(self, event: object, field: int) -> int: ...
    def CGEventGetFlags(self, event: object) -> int: ...


def is_stop_key_down(fields: KeyFields, event: object) -> bool:
    """Inspect only the virtual key and, for Esc, three control fields."""
    return (
        fields.CGEventGetIntegerValueField(event, fields.kCGKeyboardEventKeycode) == _ESCAPE
        and fields.CGEventGetIntegerValueField(event, fields.kCGKeyboardEventAutorepeat) == 0
        and fields.CGEventGetFlags(event) & _MODIFIERS == 0
        and fields.CGEventGetIntegerValueField(event, fields.kCGEventSourceUserData)
        != MAX_INPUT_TAG
    )


def advance_escape(first: float | None, now: float) -> tuple[float | None, bool]:
    """Consume a matching pair within one second; a late press starts its own pair."""
    if first is not None and 0 <= now - first <= 1:
        return None, True
    return now, False


type TapCallback = Callable[[object, int, object | None, object | None], None]
type Readiness = Literal["ready", "needs_input_monitoring", "unavailable"]
_LOG = logging.getLogger(__name__)


class QuartzTap(KeyFields, Protocol):
    kCGSessionEventTap: int
    kCGTailAppendEventTap: int
    kCGEventTapOptionListenOnly: int
    kCGEventKeyDown: int
    kCGEventTapDisabledByTimeout: int
    kCGEventTapDisabledByUserInput: int

    def CGPreflightListenEventAccess(self) -> bool: ...
    def CGEventTapCreate(
        self,
        where: int,
        place: int,
        options: int,
        mask: int,
        callback: TapCallback,
        info: None,
    ) -> object | None: ...
    def CGEventTapEnable(self, tap: object, enable: bool) -> None: ...
    def CGEventTapIsEnabled(self, tap: object) -> bool: ...


class CoreLoop(Protocol):
    kCFRunLoopDefaultMode: object

    def CFRunLoopGetCurrent(self) -> object: ...
    def CFRunLoopRunInMode(self, mode: object, timeout: float, once: bool) -> int: ...
    def CFMachPortCreateRunLoopSource(
        self, allocator: None, port: object, order: int
    ) -> object | None: ...
    def CFRunLoopAddSource(self, loop: object, source: object, mode: object) -> None: ...
    def CFRunLoopRemoveSource(self, loop: object, source: object, mode: object) -> None: ...
    def CFMachPortInvalidate(self, port: object) -> None: ...


class EscapeTap:
    """A disarmed-by-default tap; create, arm and dispatch on its run-loop thread."""

    def __init__(
        self, quartz: QuartzTap, on_stop: Callable[[], None], clock: Callable[[], float]
    ) -> None:
        self._quartz = quartz
        self._on_stop = on_stop
        self._clock = clock
        self._first: float | None = None
        self._armed = False
        self.guard: Callable[[], bool] = lambda: True
        self._recovered = False
        self.port: object | None = None
        self.readiness: Readiness = "needs_input_monitoring"
        if not quartz.CGPreflightListenEventAccess():
            return
        self.port = quartz.CGEventTapCreate(
            quartz.kCGSessionEventTap,
            quartz.kCGTailAppendEventTap,
            quartz.kCGEventTapOptionListenOnly,
            1 << quartz.kCGEventKeyDown,
            self._event,
            None,
        )
        self.readiness = "ready"
        if self.port is None:
            self.mark_unavailable()
        else:
            quartz.CGEventTapEnable(self.port, False)

    def set_armed(self, armed: bool) -> None:
        if self.port is None or self.readiness != "ready" or armed == self._armed:
            return
        self._first = None
        self._armed = armed
        self._quartz.CGEventTapEnable(self.port, armed)
        if armed and not self._quartz.CGEventTapIsEnabled(self.port):
            self.mark_unavailable()

    def mark_unavailable(self) -> None:
        if self.readiness != "unavailable":
            _LOG.warning("esc_stop_unavailable")
        self.readiness = "unavailable"
        self._first = None
        self._armed = False
        if self.port is not None:
            self._quartz.CGEventTapEnable(self.port, False)

    def _recover(self) -> None:
        port = self.port
        if not self._armed or port is None:
            return
        self._first = None
        if not self._recovered:
            self._recovered = True
            self._quartz.CGEventTapEnable(port, True)
            if self._quartz.CGEventTapIsEnabled(port):
                return
        self.mark_unavailable()

    def _event(self, proxy: object, kind: int, event: object | None, info: object | None) -> None:
        if not self._armed:
            return
        q = self._quartz
        if kind in (q.kCGEventTapDisabledByTimeout, q.kCGEventTapDisabledByUserInput):
            self._recover()
        elif (
            kind == q.kCGEventKeyDown
            and event is not None
            and self.guard()
            and is_stop_key_down(q, event)
        ):
            self._first, stop = advance_escape(self._first, self._clock())
            if stop:
                self._on_stop()


@contextmanager
def mac_escape_tap(on_stop: Callable[[], None]) -> Generator[EscapeTap]:
    """Mount a disarmed tap on the calling thread; the caller owns its run loop."""
    quartz = cast("QuartzTap", import_module("Quartz"))
    core = cast("CoreLoop", import_module("CoreFoundation"))
    tap = EscapeTap(quartz, on_stop, monotonic)
    port = tap.port
    if port is None:
        yield tap
        return
    loop = core.CFRunLoopGetCurrent()
    source = None
    try:
        source = core.CFMachPortCreateRunLoopSource(None, port, 0)
        if source is None:
            tap.mark_unavailable()
        else:
            core.CFRunLoopAddSource(loop, source, core.kCFRunLoopDefaultMode)
        yield tap
    finally:
        tap.set_armed(False)
        if source is not None:
            core.CFRunLoopRemoveSource(loop, source, core.kCFRunLoopDefaultMode)
        core.CFMachPortInvalidate(port)
        tap.port = None
