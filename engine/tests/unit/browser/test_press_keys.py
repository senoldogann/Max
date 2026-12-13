"""Unit tests: the pure key-produces-text decision, no browser involved."""

import pytest

from maxd.browser.driver.secret_guard import key_produces_text


@pytest.mark.parametrize(
    "key",
    [
        "a",
        "Z",
        "1",
        " ",
        "ş",
        "Shift+A",
        "Control+a",
        "Alt+ß",
        "Meta+x",
        "ControlOrMeta+v",
    ],
)
def test_text_producing_key(key: str) -> None:
    assert key_produces_text(key)


@pytest.mark.parametrize(
    "key",
    [
        "",
        "Enter",
        "Tab",
        "Escape",
        "ArrowLeft",
        "ArrowUp",
        "ArrowRight",
        "ArrowDown",
        "Backspace",
        "Delete",
        "Home",
        "End",
        "PageUp",
        "PageDown",
        "F1",
        "F12",
        "Dead",
        "Shift+Tab",
        "Shift+ArrowLeft",
        "Control+Enter",
        "Control+Alt+Delete",
        "Shift++",
    ],
)
def test_non_text_key(key: str) -> None:
    assert not key_produces_text(key)
