"""Validated, bounded input plans and virtual Mac key codes."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from maxd.desktop.app_id import NOT_AN_APP, is_app_identifier

_KEYS = {
    "a": 0,
    "s": 1,
    "d": 2,
    "f": 3,
    "h": 4,
    "g": 5,
    "z": 6,
    "x": 7,
    "c": 8,
    "v": 9,
    "b": 11,
    "q": 12,
    "w": 13,
    "e": 14,
    "r": 15,
    "t": 17,
    "y": 16,
    "1": 18,
    "2": 19,
    "3": 20,
    "4": 21,
    "6": 22,
    "5": 23,
    "=": 24,
    "9": 25,
    "7": 26,
    "-": 27,
    "8": 28,
    "0": 29,
    "]": 30,
    "o": 31,
    "u": 32,
    "[": 33,
    "i": 34,
    "p": 35,
    "l": 37,
    "j": 38,
    "'": 39,
    "k": 40,
    ";": 41,
    "\\": 42,
    ",": 43,
    "/": 44,
    "n": 45,
    "m": 46,
    ".": 47,
    "return": 36,
    "tab": 48,
    "space": 49,
    "backspace": 51,
    "escape": 53,
    "delete": 117,
    "home": 115,
    "end": 119,
    "pageup": 116,
    "pagedown": 121,
    "left": 123,
    "right": 124,
    "down": 125,
    "up": 126,
}
_MODIFIERS = {"cmd": 1 << 20, "shift": 1 << 17, "alt": 1 << 19, "ctrl": 1 << 18}
#: Other names the model may use for a modifier; each folds to one flag.
_MODIFIER_ALIASES = {"opt": "alt", "option": "alt"}
#: The longest menu path a menu step may walk, menu bar title included.
MENU_PATH_LIMIT = 5

_Label = Annotated[str, Field(min_length=1, max_length=200)]
_Ref = Annotated[str, Field(pattern=r"^a[1-9][0-9]{0,15}$")]
Modifier = Literal["cmd", "shift", "alt", "ctrl"]
OBSERVE_STEPS = frozenset({"wait", "expect_text"})


def modifier_flags(modifiers: list[Modifier] | None) -> int:
    return sum(_MODIFIERS[modifier] for modifier in modifiers or ())


def modifiers_of(value: str) -> tuple[str, ...]:
    """The modifier names of a chord such as ``cmd+opt+s``, aliases folded."""
    *modifiers, _ = value.lower().split("+")
    return tuple(_MODIFIER_ALIASES.get(m, m) for m in modifiers)


def chord(value: str) -> tuple[int, int]:
    modifiers = modifiers_of(value)
    key = value.lower().split("+")[-1]
    if len(set(modifiers)) != len(modifiers) or any(m not in _MODIFIERS for m in modifiers):
        raise ValueError("Use cmd, shift, opt (alt) or ctrl modifiers once each.")
    if key not in _KEYS:
        raise ValueError("Unknown desktop key.")
    return _KEYS[key], sum(_MODIFIERS[m] for m in modifiers)


def _unsafe(text: str) -> bool:
    return any(0xD800 <= ord(c) <= 0xDFFF or (ord(c) < 32 and c not in "\n\t") for c in text)


def text_chunks(text: str, capacity: int) -> tuple[tuple[int, str], ...]:
    if capacity < 2:
        raise ValueError("A chunk must hold any Unicode code point.")
    result: list[tuple[int, str]] = []
    start = units = 0
    for index, character in enumerate(text):
        width = 2 if ord(character) > 0xFFFF else 1
        if units + width > capacity:
            result.append((units, text[start:index]))
            start, units = index, 0
        units += width
    if units:
        result.append((units, text[start:]))
    return tuple(result)


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    action: Literal[
        "click",
        "type",
        "paste",
        "press",
        "scroll",
        "focus",
        "open",
        "menu",
        "key_combo",
        "select",
        "double_click",
        "right_click",
        "hover",
        "drag",
        "set_value",
        "wait",
        "expect_text",
    ]
    ref: _Ref | None = None
    to_ref: _Ref | None = None
    modifiers: list[Modifier] | None = Field(default=None, min_length=1, max_length=4)
    seconds: float | None = Field(default=None, gt=0, le=2, allow_inf_nan=False)
    text: str | None = Field(default=None, min_length=1, max_length=4000)
    key: str | None = Field(default=None, min_length=1, max_length=40)
    delta: int | None = Field(default=None, ge=-1200, le=1200)
    app: str | None = Field(default=None, min_length=1, max_length=200)
    #: A menu step's titles from the menu bar down, e.g. ["File", "Save As…"].
    path: list[_Label] | None = Field(default=None, min_length=2, max_length=MENU_PATH_LIMIT)
    #: The title of the item a select step chooses in a popup button.
    option: _Label | None = None

    @model_validator(mode="after")
    def check_fields(self) -> Self:
        required = {
            "click": {"ref"},
            "type": {"ref", "text"},
            "paste": {"ref", "text"},
            "press": {"ref", "key"},
            "scroll": {"ref", "delta"},
            "focus": {"app"},
            "open": {"app"},
            "menu": {"path"},
            "key_combo": {"key"},
            "select": {"ref", "option"},
            "double_click": {"ref"},
            "right_click": {"ref"},
            "hover": {"ref"},
            "drag": {"ref", "to_ref"},
            "set_value": {"ref", "text"},
            "wait": {"seconds"},
            "expect_text": {"text"},
        }[self.action]
        optional = {"click": "modifiers", "right_click": "option"}.get(self.action)
        if optional and optional in self.model_fields_set:
            required.add(optional)
        if self.model_fields_set != {"action", *required} or any(
            getattr(self, f) is None for f in required
        ):
            raise ValueError("Provide only the fields for this desktop action.")
        if self.action == "open" and self.app is not None and not is_app_identifier(self.app):
            raise ValueError(NOT_AN_APP)
        if self.key is not None:
            chord(self.key)
        if self.action == "key_combo" and self.key is not None and not modifiers_of(self.key):
            raise ValueError("A key_combo needs cmd, opt, ctrl or shift; use press for one key.")
        if self.to_ref is not None and self.to_ref == self.ref:
            raise ValueError("Drag needs two distinct desktop references.")
        if self.modifiers and len(set(self.modifiers)) != len(self.modifiers):
            raise ValueError("Do not repeat a click modifier.")
        if self.action == "expect_text" and (self.text is None or not self.text.strip()):
            raise ValueError("Expected text must not be blank.")
        if self.delta == 0:
            raise ValueError("Scroll delta must be nonzero.")
        labels = [*(self.path or ()), *([self.option] if self.option is not None else [])]
        if any(_unsafe(label) or "\n" in label or "\t" in label for label in labels):
            raise ValueError("Unsupported menu or option title.")
        if self.text is not None and _unsafe(self.text):
            raise ValueError("Unsupported text character.")
        return self
