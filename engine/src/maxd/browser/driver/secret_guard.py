"""Refuse model typing into password and one-time-code fields (task 225).

The driver calls these right before a type or a text-producing press. The
field's DOM facts are read in the element's own frame (or, for a press
with no ref, in whatever frame holds focus) and judged by the pure
``is_secret_field``. The refusal is one fixed message that never echoes
the text.
"""

from typing import cast

from playwright.async_api import ElementHandle, Frame, JSHandle, Locator, Page

from maxd.browser.driver.secret_fields import FieldFacts, is_secret_field
from maxd.browser.driver.types import SecretFieldError

# The refusal for a secret field, shared by type and press so both
# report the same fixed message and never echo the text.
_SECRET_FIELD_MESSAGE = (
    "Max never types into password or one-time-code fields. "
    "Ask the owner to type it themselves in the live browser view, "
    "or use a saved login."
)


# Modifier keys Playwright accepts in a "Modifier+key" press.
_TEXT_KEY_MODIFIERS = frozenset(
    {"Shift", "Control", "Ctrl", "Alt", "Meta", "Command", "Option", "ControlOrMeta"}
)


def key_produces_text(key: str) -> bool:
    """Whether pressing this key types a character into the focused field.

    A single character does, and so does a modifier plus a single
    character ("Shift+A"). Named keys do not: Enter, Tab, Escape, the
    arrows, Backspace and the rest move focus or edit, they never put a
    new character in.
    """
    parts = key.split("+")
    if len(parts) == 1:
        return len(key) == 1
    return len(parts[-1]) == 1 and all(part in _TEXT_KEY_MODIFIERS for part in parts[:-1])


async def refuse_secret_press(page: Page, locator: Locator | None, timeout_ms: int) -> None:
    """Refuse a text-producing press whose target is a secret field.

    With a ref the target is that locator; without one it is whatever
    has focus, which may live inside an iframe. A press is the same
    typing as a type step one key at a time, so it gets the same
    refusal instead of slipping past `_type_text`.
    """
    facts = (
        await _field_facts(locator, timeout_ms)
        if locator is not None
        else await _focused_field_facts(page)
    )
    if facts is not None and is_secret_field(facts):
        raise SecretFieldError(_SECRET_FIELD_MESSAGE)


# The focused element, walking document.activeElement down through
# same-process iframes. A cross-origin iframe answers "cross-origin":
# its document cannot be read from the parent, so the caller checks
# that frame's own document instead. Returns the element, None when
# nothing focusable has focus, or the string marker.
_FOCUSED_ELEMENT = """() => {
    let element = document.activeElement;
    let depth = 0;
    while (element && element.tagName === 'IFRAME' && depth < 10) {
        let inner;
        try { inner = element.contentDocument; } catch (e) { return 'cross-origin'; }
        if (!inner) return 'cross-origin';
        element = inner.activeElement;
        depth += 1;
    }
    return element;
}"""


async def _focused_field_facts(page: Page) -> FieldFacts | None:
    """The DOM facts of the focused element, wherever it lives.

    The main frame's walk covers the page and its same-process iframes.
    When focus sits in a cross-origin iframe, each frame's own document
    is asked whether it has focus, and the facts are read there.
    """
    facts = await _active_facts(page)
    if not isinstance(facts, str):
        return facts
    for frame in page.frames:
        if frame is page.main_frame:
            continue
        if await frame.evaluate("() => document.hasFocus()"):
            nested = await _active_facts(frame)
            if not isinstance(nested, str):
                return nested
    return None


async def _active_facts(target: Page | Frame) -> FieldFacts | str | None:
    """The facts of ``target``'s focused element, or "cross-origin"."""
    handle: JSHandle = await target.evaluate_handle(_FOCUSED_ELEMENT)
    try:
        element = handle.as_element()
        if element is not None:
            return await _facts_of_element(element)
        value = await handle.json_value()
        return "cross-origin" if value == "cross-origin" else None
    finally:
        await handle.dispose()


async def _facts_of_element(element: ElementHandle) -> FieldFacts:
    # ElementHandle.evaluate takes no timeout; the handle is already
    # resolved, so the read itself is a single round trip.
    raw = cast(dict[str, str], await element.evaluate(_FIELD_FACTS))
    return _facts_from_raw(raw)


def _facts_from_raw(raw: dict[str, str]) -> FieldFacts:
    return FieldFacts(
        tag=raw.get("tag", ""),
        input_type=raw.get("type", ""),
        autocomplete=raw.get("autocomplete", ""),
        role=raw.get("role", ""),
        name=raw.get("name", ""),
    )


# The target's own DOM facts: tag, type, autocomplete, role and accessible
# name. Only attributes and labels are read, never a field value, and never
# the text about to be typed.
_FIELD_FACTS = """element => {
    const clean = text => (text || '').replace(/\\s+/g, ' ').trim().slice(0, 200);
    const label = element.labels && element.labels.length
        ? clean(element.labels[0].innerText || element.labels[0].textContent) : '';
    return {
        tag: (element.tagName || '').toLowerCase(),
        type: (element.getAttribute('type') || '').toLowerCase(),
        autocomplete: (element.getAttribute('autocomplete') || '').toLowerCase(),
        role: (element.getAttribute('role') || '').trim().split(/\\s+/)[0] || '',
        name: clean(element.getAttribute('aria-label')) || label
            || clean(element.getAttribute('placeholder')),
    };
}"""


async def _field_facts(locator: Locator, timeout_ms: int) -> FieldFacts:
    """The target's DOM facts, read in the frame the element lives in.

    A ref may point into an iframe; ``locator.evaluate`` runs there, so a
    password field inside a frame is refused just like one on the page.
    The check runs just before typing, not at approval time, so a field
    that changed since the snapshot is still caught.
    """
    raw = cast(dict[str, str], await locator.evaluate(_FIELD_FACTS, timeout=timeout_ms))
    return _facts_from_raw(raw)


async def refuse_secret_field(locator: Locator, timeout_ms: int) -> None:
    """Refuse a type step whose live target is a secret field."""
    if is_secret_field(await _field_facts(locator, timeout_ms)):
        raise SecretFieldError(_SECRET_FIELD_MESSAGE)


__all__ = ["key_produces_text", "refuse_secret_field", "refuse_secret_press"]
