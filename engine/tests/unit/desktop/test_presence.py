"""Unit tests: owner presence from the HID idle clock (task 609)."""

from maxd.desktop.presence import OwnerPresence, idle_seconds, is_away, owner_input_at


def test_away_boundary_is_inclusive() -> None:
    assert is_away(100.0, 700.0, 600)
    assert not is_away(100.0, 699.9, 600)
    assert not is_away(None, 10_000.0, 600)


def test_own_input_is_not_the_owners() -> None:
    # Input inside our span (with slack) leaves the known owner time.
    assert owner_input_at(150.0, (140.0, 160.0), 100.0) == 100.0
    assert owner_input_at(139.5, (140.0, 160.0), 100.0) == 100.0
    assert owner_input_at(160.5, (140.0, 160.0), 100.0) == 100.0
    # Outside the span it is the owner's, and never moves known back.
    assert owner_input_at(200.0, (140.0, 160.0), 100.0) == 200.0
    assert owner_input_at(50.0, None, 100.0) == 100.0
    assert owner_input_at(None, (140.0, 160.0), 100.0) == 100.0
    assert owner_input_at(200.0, None, None) == 200.0


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.idle: float | None = 700.0

    def time(self) -> float:
        return self.now

    def read_idle(self) -> float | None:
        return self.idle


def test_presence_away_then_own_input_then_owner_return() -> None:
    clock = _Clock()
    presence = OwnerPresence(clock.read_idle, clock.time, 600)
    # Last input 700 s ago: the owner is away.
    assert presence.away()
    # Our real-pointer step resets the idle clock; still away afterwards.
    presence.note_own_input(1000.0, 1002.0)
    clock.now, clock.idle = 1002.0, 0.0
    assert presence.away()
    clock.now, clock.idle = 1300.0, 298.0
    assert presence.away()
    # The owner touches the Mac: at the next step boundary, present.
    clock.now, clock.idle = 1400.0, 0.0
    assert not presence.away()
    clock.now, clock.idle = 1999.0, 599.0
    assert not presence.away()
    clock.now, clock.idle = 2000.0, 600.0
    assert presence.away()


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
