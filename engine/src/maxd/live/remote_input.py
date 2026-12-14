"""What the owner does to a held run's page from the live view.

Ported from Dot's ``src/dotagent/browser/remote_input.py`` at commit
``c72dfdb3e``: pointer, wheel and key events, each place given as a
fraction of the picture, which the page's own size in CSS pixels turns
into a point, so the screencast's scaling and Chrome's zoom do not move
it. The owner acts here, not Max: the events pass no policy, and nothing
of what is typed is kept, only how many clicks and scrolls there were
and whether anything was typed. Where Dot dispatched through
Playwright's mouse and keyboard, Max sends the same input as raw CDP
``Input.dispatch*`` calls on the run's page, so the mapping from an
event to its CDP calls is a pure function the tests pin down.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

type MouseButton = Literal["left", "right"]
# A place on the picture, from its left or top edge (0) to its right or bottom edge (1).
type Fraction = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
# How far one wheel event scrolls, in CSS pixels either way.
type WheelDelta = Annotated[float, Field(ge=-4000.0, le=4000.0, allow_inf_nan=False)]
type ClickCount = Annotated[int, Field(ge=1, le=3)]
# A key or a chord as the apps name them, after Dot: up to four modifiers, then one
# printable character or a named key ("Enter", "Backspace", "ArrowLeft", "F5",
# "Shift+Tab", "Meta+a").
KEY_PATTERN: str = (
    r"^(?:(?:Shift|Control|Alt|Meta|ControlOrMeta)\+){0,4}(?:[!-~]|[A-Z][A-Za-z0-9]{1,15})$"
)
_KEY_CHARS: int = 32
_TEXT_CHARS: int = 500
_BATCH_EVENTS: int = 64

# CDP modifier bits (Input.dispatchKeyEvent ``modifiers``).
_MODIFIER_BITS: dict[str, int] = {"Alt": 1, "Control": 2, "Meta": 4, "Shift": 8}
# CDP mouse ``buttons`` bits: the buttons held down after the event.
_BUTTON_BITS: dict[str, int] = {"left": 1, "right": 2}

# Named keys the apps may send: the CDP ``key``, ``code`` and
# ``windowsVirtualKeyCode`` each one dispatches as. A name outside this
# table is refused when the batch is parsed, never halfway through it.
_NAMED_KEYS: dict[str, tuple[str, str, int]] = {
    "Enter": ("Enter", "Enter", 13),
    "Tab": ("Tab", "Tab", 9),
    "Backspace": ("Backspace", "Backspace", 8),
    "Delete": ("Delete", "Delete", 46),
    "Escape": ("Escape", "Escape", 27),
    "Space": (" ", "Space", 32),
    "ArrowUp": ("ArrowUp", "ArrowUp", 38),
    "ArrowDown": ("ArrowDown", "ArrowDown", 40),
    "ArrowLeft": ("ArrowLeft", "ArrowLeft", 37),
    "ArrowRight": ("ArrowRight", "ArrowRight", 39),
    "Home": ("Home", "Home", 36),
    "End": ("End", "End", 35),
    "PageUp": ("PageUp", "PageUp", 33),
    "PageDown": ("PageDown", "PageDown", 34),
    "Insert": ("Insert", "Insert", 45),
    "CapsLock": ("CapsLock", "CapsLock", 20),
    "Shift": ("Shift", "ShiftLeft", 16),
    "Control": ("Control", "ControlLeft", 17),
    "Alt": ("Alt", "AltLeft", 18),
    "Meta": ("Meta", "MetaLeft", 91),
    **{f"F{n}": (f"F{n}", f"F{n}", 111 + n) for n in range(1, 13)},
}


class _Event(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PointerMove(_Event):
    kind: Literal["move"]
    x: Fraction
    y: Fraction


class PointerDown(_Event):
    kind: Literal["down"]
    x: Fraction
    y: Fraction
    button: MouseButton
    clicks: ClickCount


class PointerUp(_Event):
    kind: Literal["up"]
    x: Fraction
    y: Fraction
    button: MouseButton
    clicks: ClickCount


class Wheel(_Event):
    kind: Literal["wheel"]
    x: Fraction
    y: Fraction
    dx: WheelDelta
    dy: WheelDelta


class KeyPress(_Event):
    kind: Literal["key"]
    key: str = Field(max_length=_KEY_CHARS, pattern=KEY_PATTERN)

    @field_validator("key")
    @classmethod
    def _known_key(cls, key: str) -> str:
        # The message names no key: a refusal must not echo what was typed.
        # An empty name is "+" itself, which the chord spelling cannot
        # carry; the apps send it as text.
        name = key.rsplit("+", 1)[-1]
        if not name or (len(name) > 1 and name not in _NAMED_KEYS):
            raise ValueError("unknown key name")
        return key


class TextInput(_Event):
    kind: Literal["text"]
    text: str = Field(min_length=1, max_length=_TEXT_CHARS)


type InputEvent = Annotated[
    PointerMove | PointerDown | PointerUp | Wheel | KeyPress | TextInput,
    Field(discriminator="kind"),
]


class InputBatch(_Event):
    """The events the live view sends at once, in the order they happened."""

    events: list[InputEvent] = Field(min_length=1, max_length=_BATCH_EVENTS)


@dataclass(frozen=True, slots=True)
class InputTally:
    """What the owner did on the page during one hold, as counts only:
    presses of a button, wheel events, whether anything was typed, and
    the buttons still down, which are let go once the hold is over."""

    clicks: int = 0
    scrolls: int = 0
    typed: bool = False
    buttons_down: frozenset[MouseButton] = frozenset()


NO_INPUT = InputTally()


def tally_after(tally: InputTally, events: Sequence[InputEvent]) -> InputTally:
    """``tally`` with ``events`` counted in: a press is a click, a wheel
    event a scroll, a key or text is typing. The events themselves are
    never kept."""
    clicks, scrolls, typed = tally.clicks, tally.scrolls, tally.typed
    down: set[MouseButton] = set(tally.buttons_down)
    for event in events:
        match event:
            case PointerDown(button=button):
                clicks += 1
                down.add(button)
            case PointerUp(button=button):
                down.discard(button)
            case Wheel():
                scrolls += 1
            case KeyPress() | TextInput():
                typed = True
            case PointerMove():
                pass
    return InputTally(clicks, scrolls, typed, frozenset(down))


def _buttons(down: frozenset[MouseButton]) -> int:
    return sum(_BUTTON_BITS[button] for button in down)


def _key_calls(key: str) -> list[tuple[str, dict[str, object]]]:
    """One key or chord as its CDP ``Input.dispatchKeyEvent`` down and up.

    Text rides on the down event only when nothing but Shift modifies a
    printable character, so a shortcut (Meta+a) never inserts its letter.
    """
    parts = key.split("+")
    name, modifier_names = parts[-1], parts[:-1]
    modifiers = 0
    for modifier in modifier_names:
        # The apps send ControlOrMeta for the platform shortcut key; the
        # page runs on the owner's Mac, so it is Meta there.
        modifiers |= _MODIFIER_BITS["Meta" if modifier == "ControlOrMeta" else modifier]
    text: str | None = None
    if len(name) == 1:
        shifted = name.upper() if "Shift" in modifier_names else name
        code = f"Key{name.upper()}" if name.isalpha() else f"Digit{name}" if name.isdigit() else ""
        virtual = ord(name.upper()) if name.isalnum() else 0
        key_name = shifted
        shortcut = _MODIFIER_BITS["Alt"] | _MODIFIER_BITS["Control"] | _MODIFIER_BITS["Meta"]
        if not modifiers & shortcut:
            text = shifted
    else:
        key_name, code, virtual = _NAMED_KEYS[name]
        if name == "Enter" and not modifiers:
            text = "\r"
    params: dict[str, object] = {
        "key": key_name,
        "code": code,
        "windowsVirtualKeyCode": virtual,
        "nativeVirtualKeyCode": virtual,
        "modifiers": modifiers,
    }
    down = {**params, "type": "keyDown"}
    if text is not None:
        down["text"] = text
        down["unmodifiedText"] = name if len(name) == 1 else text
    return [
        ("Input.dispatchKeyEvent", down),
        ("Input.dispatchKeyEvent", {**params, "type": "keyUp"}),
    ]


def cdp_calls(
    events: Sequence[InputEvent], width: float, height: float, tally: InputTally
) -> list[tuple[str, dict[str, object]]]:
    """``events`` as the CDP calls that do them on a page ``width`` x
    ``height`` CSS pixels, in order. ``tally`` is the hold's tally
    before the batch; its buttons still down set each mouse event's
    ``buttons`` bits. Pure: the caller sends the calls and keeps only
    ``tally_after(tally, events)``."""
    calls: list[tuple[str, dict[str, object]]] = []
    down: set[MouseButton] = set(tally.buttons_down)
    for event in events:
        match event:
            case PointerMove(x=x, y=y):
                calls.append(
                    (
                        "Input.dispatchMouseEvent",
                        {
                            "type": "mouseMoved",
                            "x": x * width,
                            "y": y * height,
                            "buttons": _buttons(frozenset(down)),
                        },
                    )
                )
            case PointerDown(x=x, y=y, button=button, clicks=clicks):
                down.add(button)
                calls.append(
                    (
                        "Input.dispatchMouseEvent",
                        {
                            "type": "mousePressed",
                            "x": x * width,
                            "y": y * height,
                            "button": button,
                            "buttons": _buttons(frozenset(down)),
                            "clickCount": clicks,
                        },
                    )
                )
            case PointerUp(x=x, y=y, button=button, clicks=clicks):
                down.discard(button)
                calls.append(
                    (
                        "Input.dispatchMouseEvent",
                        {
                            "type": "mouseReleased",
                            "x": x * width,
                            "y": y * height,
                            "button": button,
                            "buttons": _buttons(frozenset(down)),
                            "clickCount": clicks,
                        },
                    )
                )
            case Wheel(x=x, y=y, dx=dx, dy=dy):
                calls.append(
                    (
                        "Input.dispatchMouseEvent",
                        {
                            "type": "mouseWheel",
                            "x": x * width,
                            "y": y * height,
                            "deltaX": dx,
                            "deltaY": dy,
                            "buttons": _buttons(frozenset(down)),
                        },
                    )
                )
            case KeyPress(key=key):
                calls.extend(_key_calls(key))
            case TextInput(text=text):
                calls.append(("Input.insertText", {"text": text}))
    return calls


def release_calls(buttons: frozenset[MouseButton]) -> list[tuple[str, dict[str, object]]]:
    """Let go of ``buttons``, which a press from the live view left down
    when its release never came. The point is the page's corner; the
    release, not the place, is what the page must not miss."""
    return [
        (
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": 0.0, "y": 0.0, "button": button, "buttons": 0},
        )
        for button in sorted(buttons)
    ]
