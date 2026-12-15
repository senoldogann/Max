"""Unit tests: owner presence from the HID idle clock (task 609)."""

from maxd.desktop.presence import OwnerPresence, idle_seconds, is_away, owner_input_at


def test_away_boundary_is_inclusive() -> None:
    assert is_away(100.0, 700.0, 600)
    assert not is_away(100.0, 699.9, 600)
    assert not is_away(None, 10_000.0, 600)


def test_own_input_is_not_the_owners() -> None:
    """Task 609 review, finding 1: only [began, ended + ~50 ms] is ours.

    Input inside a span may be the owner's (it is indistinguishable from
    ours), so the known owner time advances to at least the span's end.
    Input before the span or past the short tail is the owner's.
    """
    spans = [(140.0, 160.0)]
    assert owner_input_at(150.0, spans, 100.0) == 160.0
    assert owner_input_at(160.04, spans, 100.0) == 160.0
    assert owner_input_at(139.5, spans, 100.0) == 139.5
    assert owner_input_at(160.06, spans, 100.0) == 160.06
    # Spans do not merge: input between two spans is the owner's.
    two = [(140.0, 160.0), (170.0, 180.0)]
    assert owner_input_at(165.0, two, 100.0) == 165.0
    assert owner_input_at(175.0, two, 100.0) == 180.0
    # Outside any span it is the owner's, and never moves known back.
    assert owner_input_at(200.0, spans, 100.0) == 200.0
    assert owner_input_at(150.0, spans, 170.0) == 170.0
    assert owner_input_at(50.0, [], 100.0) == 100.0
    assert owner_input_at(None, spans, 100.0) == 100.0
    assert owner_input_at(200.0, [], None) == 200.0


def test_overlapping_own_spans_advance_to_the_latest_end() -> None:
    """Attacker review minor 1: the first containing span won, so input
    inside two overlapping spans advanced known only to the earlier end."""
    spans = [(140.0, 160.0), (150.0, 180.0)]
    assert owner_input_at(155.0, spans, 100.0) == 180.0
    assert owner_input_at(155.0, spans[::-1], 100.0) == 180.0
    assert owner_input_at(155.0, spans, 190.0) == 190.0


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.idle: float | None = 700.0

    def time(self) -> float:
        return self.now

    def read_idle(self) -> float | None:
        return self.idle


def test_presence_away_then_own_input_then_owner_return() -> None:
    """Task 609 review, finding 1: a step's span may hide owner input.

    After our own step the owner counts as present until the threshold
    passes from the span's end with no further input.
    """
    clock = _Clock()
    presence = OwnerPresence(clock.read_idle, clock.time, 600)
    # Last input 700 s ago: the owner is away.
    assert presence.away()
    # Our real-pointer step resets the idle clock. The input inside the
    # span could be the owner's, so presence fails closed afterwards.
    presence.note_own_input(1000.0, 1002.0)
    clock.now, clock.idle = 1002.0, 0.0
    assert not presence.away()
    clock.now, clock.idle = 1601.0, 599.0
    assert not presence.away()
    clock.now, clock.idle = 1602.0, 600.0
    assert presence.away()
    # The owner touches the Mac: at the next step boundary, present.
    clock.now, clock.idle = 1700.0, 0.0
    assert not presence.away()
    clock.now, clock.idle = 2299.0, 599.0
    assert not presence.away()
    clock.now, clock.idle = 2300.0, 600.0
    assert presence.away()


def test_owner_input_between_steps_is_present_at_next_boundary() -> None:
    """Task 609 review, finding 1: owner input between steps was Max's.

    The 1 s slack (and merged spans) attributed it to our span, so the
    next boundary still reported the owner away.
    """
    clock = _Clock()
    presence = OwnerPresence(clock.read_idle, clock.time, 600)
    assert presence.away()
    presence.note_own_input(1000.0, 1001.0)
    # The owner moves the mouse half a second after our step ends.
    clock.now, clock.idle = 1001.5, 0.0
    assert not presence.away()


def test_owner_input_before_each_step_boundary_is_present() -> None:
    """Task 609 review, finding 1 probe: a touch before every boundary.

    The owner moves the mouse 0.05 s before each of 5 step boundaries;
    every boundary must report the owner present. Steps are noted
    regardless, as in the probe, to model a batch that keeps sending.
    """
    clock = _Clock()
    presence = OwnerPresence(clock.read_idle, clock.time, 600)
    assert presence.away()
    for step in range(5):
        began = 1000.0 + step
        presence.note_own_input(began, began + 0.5)
        # Owner input 0.05 s before the next boundary at began + 1.
        clock.now, clock.idle = began + 1.0, 0.05
        assert not presence.away()


def test_touch_after_a_step_counts_at_the_next_batch() -> None:
    """Task 609 review, finding 1 probe: one touch, then stillness.

    A touch 0.75 s after a step, then 30 s still: the next batch must
    see the owner present. The 31 s threshold makes the touch decide:
    counted, it is 30 s old; ignored, the known time is long past.
    """
    assert owner_input_at(1002.75, [(1000.0, 1002.0)], 300.0) == 1002.75
    clock = _Clock()
    presence = OwnerPresence(clock.read_idle, clock.time, 31)
    assert presence.away()
    presence.note_own_input(1000.0, 1002.0)
    clock.now, clock.idle = 1032.75, 30.0
    assert not presence.away()


def test_unreadable_idle_counts_as_present() -> None:
    clock = _Clock()
    clock.idle = None
    assert not OwnerPresence(clock.read_idle, clock.time, 600).away()

    def boom() -> float | None:
        raise RuntimeError("no clock")

    assert not OwnerPresence(boom, clock.time, 600).away()
    assert not OwnerPresence(lambda: -1.0, clock.time, 600).away()


class _Quartz:
    kCGEventSourceStateHIDSystemState = 1
    kCGAnyInputEventType = 0xFFFFFFFF

    def __init__(self, value: float) -> None:
        self.value = value
        self.seen: tuple[int, int] | None = None

    def CGEventSourceSecondsSinceLastEventType(self, state: int, event_type: int) -> float:
        self.seen = (state, event_type)
        if self.value < 0:
            raise RuntimeError("unreadable")
        return self.value


def test_idle_seconds_adapter() -> None:
    quartz = _Quartz(42.5)
    assert idle_seconds(quartz) == 42.5
    assert quartz.seen == (1, 0xFFFFFFFF)
    assert idle_seconds(_Quartz(-1.0)) is None
