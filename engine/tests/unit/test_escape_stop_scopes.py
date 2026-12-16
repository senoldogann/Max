"""Task 694: double Esc can only stop a run whose input scope is still current."""

from maxd.desktop.escape_stop import EscapeStop, bind_input, input_scope, silence_escape


def test_nested_input_scopes_and_expired_receipts() -> None:
    stop = EscapeStop(lambda: 0.0)
    with bind_input(stop, "desktop"), input_scope():
        old = stop.scope()
        assert old[1] == ("desktop",)
        with bind_input(stop, "browser"), input_scope():
            assert stop.scope()[1] == ("desktop", "browser")
        assert not stop.confirm(old)
        assert stop.confirm(stop.scope())
    assert stop.scope()[1] == ()


def test_temporary_external_escape_suppression_invalidates_the_pair() -> None:
    stop = EscapeStop(lambda: 0.0)
    with bind_input(stop, "desktop"), input_scope():
        before = stop.scope()
        with silence_escape():
            assert stop.scope()[1] == ()
            assert not stop.confirm(before)
        after = stop.scope()
        assert after[1] == before[1]
        assert not stop.confirm(before)


def test_pointer_uses_only_latest_visible_owner_until_its_deadline() -> None:
    now = [0.0]
    stop = EscapeStop(lambda: now[0])
    visible = ["second"]
    stop.pointer(lambda: "first")
    stop.pointer(lambda: visible[0] or None)
    receipt = stop.scope()
    assert receipt[1] == ("second",)
    visible[0] = ""
    stop.pointer_changed()
    assert not stop.confirm(receipt)
    assert not stop.scope()[1]
    visible[0] = "second"
    stop.pointer_changed()
    assert stop.scope()[1] == ("second",)
    now[0] = 4.0
    assert stop.scope()[1] == ()
