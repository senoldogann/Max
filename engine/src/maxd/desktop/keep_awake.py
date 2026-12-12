"""Keep the Mac awake while a run is active (task 250, item 4).

While any run is active, maxd holds a macOS power assertion of type
``PreventUserIdleSystemSleep`` so a scheduled run does not stall when the
Mac would idle-sleep. The display may still sleep.

The hold/release decision is pure (:func:`decide`); the side effect sits in
a thin adapter around ``IOPMAssertionCreateWithName`` and
``IOPMAssertionRelease``. No IOKit wrapper is in the dependency set, so the
adapter calls IOKit and CoreFoundation through ``ctypes``, typed strictly.
Assertion calls run on a one-worker executor, in order, so the event loop
never waits on powerd.
"""

import ctypes
import logging
import sys
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from ctypes import CDLL
from enum import Enum
from typing import Protocol, cast

logger = logging.getLogger(__name__)

#: The name macOS shows for the assertion, for example in
#: ``pmset -g assertions``.
ASSERTION_NAME = "Max is working on a task"

_ASSERTION_TYPE = "PreventUserIdleSystemSleep"
# kIOPMAssertionLevelOn.
_LEVEL_ON = 255
# kCFStringEncodingUTF8.
_UTF8 = 0x08000100
_CORE_FOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
_IOKIT = "/System/Library/Frameworks/IOKit.framework/IOKit"


class KeepAwakeAction(Enum):
    NONE = "none"
    TAKE = "take"
    RELEASE = "release"


def decide(before: int, after: int) -> KeepAwakeAction:
    """What a change in the active-run count means for the assertion.

    The first run takes it (0 -> 1) and the last run releases it
    (1 -> 0); every other change leaves it as it is.
    """
    if before < 0 or after < 0:
        raise ValueError("active run counts cannot be negative")
    if before == 0 and after > 0:
        return KeepAwakeAction.TAKE
    if before > 0 and after == 0:
        return KeepAwakeAction.RELEASE
    return KeepAwakeAction.NONE


class PowerAssertion(Protocol):
    """One held power assertion. Both calls return an ``IOReturn`` code."""

    def take(self) -> int: ...

    def release(self) -> int: ...


class _CoreFoundation(Protocol):
    # With restype = c_void_p, ctypes returns a plain int (or None for
    # NULL), not a c_void_p instance.
    def CFStringCreateWithCString(
        self, alloc: ctypes.c_void_p | None, text: bytes, encoding: int
    ) -> int | None: ...

    def CFRelease(self, ref: ctypes.c_void_p) -> None: ...


class _IOKit(Protocol):
    def IOPMAssertionCreateWithName(
        self,
        assertion_type: ctypes.c_void_p,
        level: int,
        name: ctypes.c_void_p,
        assertion_id: ctypes.c_void_p,
    ) -> int: ...

    def IOPMAssertionRelease(self, assertion_id: int) -> int: ...


def _load_libraries() -> tuple[_CoreFoundation, _IOKit]:
    core = CDLL(_CORE_FOUNDATION)
    core.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    core.CFStringCreateWithCString.restype = ctypes.c_void_p
    core.CFRelease.argtypes = [ctypes.c_void_p]
    core.CFRelease.restype = None
    iokit = CDLL(_IOKIT)
    iokit.IOPMAssertionCreateWithName.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    iokit.IOPMAssertionCreateWithName.restype = ctypes.c_int32
    iokit.IOPMAssertionRelease.argtypes = [ctypes.c_uint32]
    iokit.IOPMAssertionRelease.restype = ctypes.c_int32
    return cast(_CoreFoundation, core), cast(_IOKit, iokit)


def _cf_string(core: _CoreFoundation, text: str) -> ctypes.c_void_p:
    ref = core.CFStringCreateWithCString(None, text.encode("utf-8"), _UTF8)
    if not ref:
        raise OSError(f"CFStringCreateWithCString returned NULL for {text!r}")
    return ctypes.c_void_p(ref)


class MacPowerAssertion:
    """The IOKit assertion. Libraries load lazily, on the first take."""

    def __init__(self) -> None:
        self._libraries: tuple[_CoreFoundation, _IOKit] | None = None
        self._assertion_id: int | None = None

    def take(self) -> int:
        if self._assertion_id is not None:
            return 0
        if self._libraries is None:
            self._libraries = _load_libraries()
        core, iokit = self._libraries
        type_ref = _cf_string(core, _ASSERTION_TYPE)
        try:
            name_ref = _cf_string(core, ASSERTION_NAME)
            try:
                assertion_id = ctypes.c_uint32(0)
                code = iokit.IOPMAssertionCreateWithName(
                    type_ref,
                    _LEVEL_ON,
                    name_ref,
                    ctypes.c_void_p(ctypes.addressof(assertion_id)),
                )
            finally:
                core.CFRelease(name_ref)
        finally:
            core.CFRelease(type_ref)
        if code == 0:
            self._assertion_id = assertion_id.value
        return code

    def release(self) -> int:
        if self._assertion_id is None or self._libraries is None:
            return 0
        code = self._libraries[1].IOPMAssertionRelease(self._assertion_id)
        if code == 0:
            self._assertion_id = None
        return code


class _NoPowerAssertion:
    """Off macOS there is nothing to hold; the run still works."""

    def take(self) -> int:
        return 0

    def release(self) -> int:
        return 0


class KeepAwake:
    """Hold the assertion while the active-run count is above zero.

    ``run_started`` and ``run_ended`` only count and dispatch; the
    assertion calls run in order on ``executor`` (or inline when it is
    ``None``, which tests use). A failed take or release logs a warning
    and the run goes on: nothing is silently swallowed, and the next
    0 -> 1 or shutdown retries.
    """

    def __init__(self, assertion: PowerAssertion, executor: ThreadPoolExecutor | None) -> None:
        self._assertion = assertion
        self._executor = executor
        self._count = 0
        self._held = False
        self._closed = False

    def run_started(self) -> None:
        if self._closed:
            return
        before = self._count
        self._count += 1
        if decide(before, self._count) is KeepAwakeAction.TAKE:
            self._dispatch(self._take)

    def run_ended(self) -> None:
        if self._closed:
            return
        if self._count == 0:
            logger.warning("keep_awake_unbalanced_end")
            return
        before = self._count
        self._count -= 1
        if decide(before, self._count) is KeepAwakeAction.RELEASE:
            self._dispatch(self._release)

    def close(self) -> None:
        """Release whatever is held and stop the worker. Blocking."""
        if self._closed:
            return
        self._closed = True
        self._count = 0
        future = self._dispatch(self._release)
        if future is not None:
            future.result()
        if self._executor is not None:
            self._executor.shutdown(wait=True)

    def flush(self) -> None:
        """Wait until every dispatched assertion call has run."""
        if self._executor is not None and not self._closed:
            self._executor.submit(_noop).result()

    def _dispatch(self, job: Callable[[], None]) -> Future[None] | None:
        if self._executor is None:
            job()
            return None
        return self._executor.submit(job)

    def _take(self) -> None:
        if self._held:
            return
        try:
            code = self._assertion.take()
        except OSError as error:
            logger.warning(
                "keep_awake_take_failed",
                extra={"error": type(error).__name__},
                exc_info=True,
            )
            return
        if code != 0:
            logger.warning("keep_awake_take_failed", extra={"ioreturn": code})
            return
        self._held = True

    def _release(self) -> None:
        if not self._held:
            return
        try:
            code = self._assertion.release()
        except OSError as error:
            logger.warning(
                "keep_awake_release_failed",
                extra={"error": type(error).__name__},
                exc_info=True,
            )
            return
        if code != 0:
            logger.warning("keep_awake_release_failed", extra={"ioreturn": code})
            return
        self._held = False


def _noop() -> None:
    return None


def system_keep_awake() -> KeepAwake:
    """The engine's keep-awake: IOKit on macOS, a no-op elsewhere."""
    if sys.platform != "darwin":
        return KeepAwake(_NoPowerAssertion(), None)
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="keep-awake")
    return KeepAwake(MacPowerAssertion(), executor)


def disabled_keep_awake() -> KeepAwake:
    """A keep-awake that holds nothing, for tests that do not cover it."""
    return KeepAwake(_NoPowerAssertion(), None)
