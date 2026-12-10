"""Display names are normalized; forwarding data is used on one listener only."""

import pytest

from maxd.pairing.input import caller_identity, device_name


def test_names_remove_controls_and_normalize() -> None:
    assert device_name("  Cafe\u0301\u202e\x00 iPhone\u2028\u2029 ") == "Café iPhone"
    for value in ["\u202e\x0f", "x" * 65]:
        with pytest.raises(ValueError):
            device_name(value)


def test_forwarded_identity_is_scoped_to_tailnet() -> None:
    headers = ("Owner@EXAMPLE.test", "192.0.2.1, 100.64.0.2")
    assert caller_identity(False, "127.0.0.1", *headers) == ("peer:127.0.0.1", None)
    assert caller_identity(True, "127.0.0.1", *headers) == (
        "login:owner@example.test",
        "Owner@EXAMPLE.test",
    )
    assert caller_identity(True, "127.0.0.1", "", headers[1]) == ("forwarded:100.64.0.2", None)
