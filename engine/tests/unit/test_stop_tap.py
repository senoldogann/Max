"""Task 694: the emergency shortcut only considers plain, owner-like Esc key-downs."""

from collections.abc import Callable

import pytest

from maxd.desktop.stop_tap import (
    MAX_INPUT_TAG,
    BorrowedTap,
    EscapeTap,
    TapCallback,
    advance_escape,
    is_stop_key_down,
)


class EventFields:
    kCGKeyboardEventKeycode = 9
    kCGKeyboardEventAutorepeat = 8
    kCGEventSourceUserData = 42

    def __init__(self, *, code: int = 53, repeat: int = 0, flags: int = 0, tag: int = 0):
        self.reads: list[int | str] = []
        self.values = {9: code, 8: repeat, 42: tag}
        self._flags = flags

    def CGEventGetIntegerValueField(self, event: object, field: int) -> int:
        self.reads.append(field)
        return self.values[field]

    def CGEventGetFlags(self, event: object) -> int:
        self.reads.append("flags")
        return self._flags


def test_unrelated_key_reads_only_the_virtual_keycode() -> None:
    fields = EventFields(code=0)
    assert not is_stop_key_down(fields, object())
    assert fields.reads == [9]


def test_plain_escape_reads_only_the_four_permitted_fields() -> None:
    fields = EventFields()
    assert is_stop_key_down(fields, object())
    assert set(fields.reads) == {9, 8, 42, "flags"}
    assert len(fields.reads) == 4


@pytest.mark.parametrize("bit", range(16, 24))
def test_modified_escape_does_not_count(bit: int) -> None:
    assert not is_stop_key_down(EventFields(flags=1 << bit), object())


def test_repeat_and_max_generated_escape_do_not_count() -> None:
    assert not is_stop_key_down(EventFields(repeat=1), object())
    assert not is_stop_key_down(EventFields(tag=MAX_INPUT_TAG), object())


def test_exactly_one_second_counts_and_consumes_both_presses() -> None:
    first, stop = advance_escape(None, 0.0)
    assert (first, stop) == (0.0, False)
    first, stop = advance_escape(first, 1.0)
    assert (first, stop) == (None, True)
    assert advance_escape(first, 1.25) == (1.25, False)


def test_late_press_starts_a_new_pair() -> None:
    assert advance_escape(0.0, 1.001) == (1.001, False)
    assert advance_escape(5.0, 4.0) == (4.0, False)


class FakeTap(EventFields):
    kCGSessionEventTap = 1
    kCGTailAppendEventTap = 1
    kCGEventTapOptionListenOnly = 1
    kCGEventKeyDown = 10
    kCGEventFlagsChanged, kCGEventMouseMoved, kCGEventScrollWheel = 12, 5, 22
    kCGEventLeftMouseDown, kCGEventRightMouseDown, kCGEventOtherMouseDown = 1, 3, 25
    kCGEventLeftMouseDragged, kCGEventRightMouseDragged, kCGEventOtherMouseDragged = 6, 7, 27
    kCGEventTapDisabledByTimeout = 0xFFFFFFFE
    kCGEventTapDisabledByUserInput = 0xFFFFFFFF

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[int, int, int, int]] = []
        self.preflight = True
        self.enabled = False
        self.reject_enable = False
        self.set_calls: list[bool] = []
        self.callback: TapCallback | None = None

    def CGPreflightListenEventAccess(self) -> bool:
        return self.preflight

    def CGEventTapCreate(
        self,
        where: int,
        place: int,
        options: int,
        mask: int,
        callback: TapCallback,
        info: None,
    ) -> object | None:
        self.calls.append((where, place, options, mask))
        self.callback = callback
        return object()

    def CGEventTapEnable(self, tap: object, enable: bool) -> None:
        self.set_calls.append(enable)
        self.enabled = enable and not self.reject_enable

    def CGEventTapIsEnabled(self, tap: object) -> bool:
        return self.enabled

    def send(self, kind: int) -> None:
        assert self.callback is not None
        self.callback(object(), kind, object(), None)


def run_tap(native: FakeTap, clock: Callable[[], float]) -> tuple[EscapeTap, list[str]]:
    stops: list[str] = []
    tap = EscapeTap(native, lambda: stops.append("stop"), clock)
    return tap, stops


def test_preflight_denial_never_creates_a_tap() -> None:
    native = FakeTap()
    native.preflight = False
    tap, _ = run_tap(native, lambda: 0.0)
    assert tap.readiness == "needs_input_monitoring"
    assert tap.port is None
    assert native.calls == []


def test_tap_is_listen_only_for_key_down_and_disarmed_by_default() -> None:
    native = FakeTap()
    tap, stops = run_tap(native, lambda: 0.0)
    assert native.calls == [(1, 1, 1, 1 << 10)]
    assert tap.readiness == "ready"
    assert not native.enabled
    native.send(native.kCGEventKeyDown)
    assert native.reads == stops == []


def test_only_armed_escape_counts_and_pairs_do_not_cross_arms() -> None:
    native = FakeTap()
    ticks = iter((0.0, 0.25, 0.5))
    tap, stops = run_tap(native, lambda: next(ticks))
    tap.set_armed(True)
    native.send(native.kCGEventKeyDown)
    tap.set_armed(False)
    native.send(native.kCGEventKeyDown)
    tap.set_armed(True)
    native.send(native.kCGEventKeyDown)
    assert stops == []
    native.send(native.kCGEventKeyDown)
    assert stops == ["stop"]


@pytest.mark.parametrize("fails_immediately", [False, True])
def test_disabled_tap_retries_once(
    caplog: pytest.LogCaptureFixture, fails_immediately: bool
) -> None:
    native = FakeTap()
    tap, stops = run_tap(native, lambda: 0.0)
    tap.set_armed(True)
    native.enabled = False
    native.reject_enable = fails_immediately
    native.send(native.kCGEventTapDisabledByTimeout)
    if not fails_immediately:
        assert tap.readiness == "ready" and native.enabled
        native.enabled = False
    native.send(native.kCGEventTapDisabledByUserInput)
    assert tap.readiness == "unavailable"
    tap.set_armed(True)
    native.send(native.kCGEventKeyDown)
    assert not native.enabled
    assert native.reads == stops == []
    assert native.set_calls.count(True) == 2
    assert [r.message for r in caplog.records] == ["esc_stop_unavailable"]


def test_borrowed_tap_observes_only_active_untagged_input() -> None:
    """Task 696: borrowed input never examines ordinary keys or pointer content."""
    native = FakeTap()
    stops: list[bool] = []
    active = True
    tap = BorrowedTap(native)
    native.send(native.kCGEventMouseMoved)
    assert native.reads == stops == []
    assert tap.arm(stops.append, lambda: active)
    native.values[42] = MAX_INPUT_TAG
    native.send(native.kCGEventKeyDown)
    assert native.reads == [42] and stops == []
    native.values[42] = 0
    native.send(native.kCGEventMouseMoved)
    assert native.reads == [42, 42] and stops == [True]
    active = False
    native.send(native.kCGEventKeyDown)
    assert native.reads == [42, 42]
