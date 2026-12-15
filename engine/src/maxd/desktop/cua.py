"""cua-driver, the background input driver (task 609).

Steps that would take the owner's pointer or keyboard can go to the target
app's window through cua-driver in the background. Only the pinned version,
signed by Cua AI, is used; Max never installs it (:data:`INSTALL_COMMAND` is
only printed). It runs as Max's own child in embedded mode (``serve`` on a
private socket, then the ``mcp`` proxy), telemetry off, env scrubbed.
"""

import json
import logging
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, cast

from maxd.desktop.service import DesktopError
from maxd.shell.env_filter import hides_secret

#: The version measured for this use, and the team that signs its releases.
PINNED_VERSION = "0.28.2"
TEAM_ID = "YCK386LBJ7"
BUNDLE_ID = "com.trycua.driver"
#: What codesign must prove: an Apple-anchored certificate (a
#: self-signed cert can carry any OU), Cua AI's team, this bundle.
#: Parsing ``codesign -dv`` text proves none of it (finding 2).
DESIGNATED_REQUIREMENT = (f'anchor apple generic and certificate leaf[subject.OU] = "{TEAM_ID}" '
                          f'and identifier "{BUNDLE_ID}"')  # fmt: skip
DEFAULT_PATH = "/Applications/CuaDriver.app/Contents/MacOS/cua-driver"
#: The pinned release; printed for the owner, never run by Max.
INSTALL_COMMAND = ("curl -fsSL https://cua.ai/driver/install.sh | "
                   "CUA_DRIVER_RS_VERSION=0.28.2 bash -s -- --no-connect --no-test")  # fmt: skip
SESSION = "max"  # the driver session label every call repeats
START_TIMEOUT_S = 15.0
#: codesign reads the whole bundle; it took 4 to 8 s on the owner's Mac.
CHECK_TIMEOUT_S = 60.0
#: Verifying one suspended pid; far below the bundle check.
PID_CHECK_TIMEOUT_S = 10.0
#: One tool call; a hung driver must not hold a step for a minute.
CALL_TIMEOUT_S = 5.0
PX_PER_NOTCH, MAX_NOTCHES = 20, 50  # scroll pixels per notch; notch cap
TEXT_CHUNK_CHARS = 100  # per type_text call, so a stop lands in one piece
#: The keys press_key names (backspace is the driver's delete).
KEYS = frozenset({
    "return", "tab", "escape", "up", "down", "left", "right", "space",
    "delete", "home", "end", "pageup", "pagedown",
    *(f"f{n}" for n in range(1, 13)), *"abcdefghijklmnopqrstuvwxyz0123456789",
})  # fmt: skip
_MODIFIERS = {"cmd": "cmd", "shift": "shift", "alt": "alt", "opt": "alt",
              "option": "alt", "ctrl": "ctrl"}  # fmt: skip

logger = logging.getLogger(__name__)

_SAFE_TOKEN = re.compile(r"[A-Za-z0-9._-]{1,32}\Z")


def safe_token(value: str | None) -> str:
    """A driver-reported name safe to show the model, else
    ``"unrecognized"`` (finding 8)."""
    return value if value is not None and _SAFE_TOKEN.match(value) else "unrecognized"


type Arguments = Mapping[str, object]


class CuaUnavailable(Exception):
    """The driver at a path cannot be checked or is not there; ``reason`` says why."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class DriverRefused(DesktopError):
    """Refused before sending anything; only this may fall back to
    another path. ``code`` is the driver's name for why."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class NoDriver:
    """Why no cua-driver is used: the batch result carries the reason."""

    reason: str


@dataclass(frozen=True, slots=True)
class CuaResult:
    text: str
    is_error: bool
    route: str | None
    effect: str | None
    code: str | None
    structured: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class CuaFrame:
    """A capture's pixel frame: window bounds in points, capture width in pixels."""

    bounds: tuple[float, float, float, float]
    width_px: int


class BackgroundDriver(Protocol):
    """What dispatch needs of a background driver: one tool call."""

    def call(self, tool: str, arguments: Arguments) -> CuaResult: ...


def capture_args(
    pid: int, window_id: int, width: float, height: float, screenshot_path: str
) -> dict[str, object]:
    """A capture of the window alone, about a pixel per point; it sets
    the frame the driver reads the next step's x and y in."""
    return {"pid": pid, "window_id": window_id, "include_accessibility_tree": False,
            "max_dimension": max(1, round(max(width, height))),
            "screenshot_out_file": screenshot_path, "session": SESSION}  # fmt: skip


def click_args(pid: int, window_id: int, x: int, y: int) -> dict[str, object]:
    return {"pid": pid, "window_id": window_id, "x": x, "y": y, "button": "left",
            "count": 1, "delivery_mode": "background", "session": SESSION}  # fmt: skip


def type_args(pid: int, window_id: int, text: str) -> dict[str, object]:
    return {"pid": pid, "window_id": window_id, "text": text,
            "delivery_mode": "background", "session": SESSION}  # fmt: skip


def key_args(pid: int, window_id: int, key: str, modifiers: Sequence[str]) -> dict[str, object]:
    return {"pid": pid, "window_id": window_id, "key": key, "modifiers": list(modifiers),
            "delivery_mode": "background", "session": SESSION}  # fmt: skip


def scroll_args(pid: int, window_id: int, x: int, y: int, delta: int) -> dict[str, object]:
    """A scroll of ``delta`` pixels; negative scrolls down."""
    return {"pid": pid, "window_id": window_id, "x": x, "y": y,
            "direction": "down" if delta < 0 else "up",
            "amount": notches_of(abs(delta)), "by": "line",
            "delivery_mode": "background", "session": SESSION}  # fmt: skip


def notches_of(px: int) -> int:
    """Wheel notches for ``px`` pixels of scroll, clamped to 1..50."""
    return max(1, min(MAX_NOTCHES, round(px / PX_PER_NOTCH)))


def chunks_of(text: str, size: int = TEXT_CHUNK_CHARS) -> list[str]:
    return [text[start : start + size] for start in range(0, len(text), size)]


def cua_key(value: str) -> tuple[str, tuple[str, ...]] | None:
    """A Max chord as driver key/modifiers, or ``None`` if unnamed."""
    parts = value.lower().split("+")
    modifiers = tuple(_MODIFIERS.get(part, "") for part in parts[:-1])
    key = "delete" if parts[-1] == "backspace" else parts[-1]
    if not all(modifiers) or key not in KEYS or parts[-1] == "delete":
        return None
    return key, modifiers


def frame_of(structured: Mapping[str, object]) -> CuaFrame:
    """The pixel frame of a capture's structured answer."""
    raw_bounds, width = structured.get("window_bounds"), structured.get("screenshot_width")
    if (not isinstance(raw_bounds, Mapping) or not isinstance(width, int)
            or isinstance(width, bool) or width <= 0):  # fmt: skip
        raise DriverRefused("cua-driver gave no pixel frame; nothing was sent.", "no_frame")
    bounds = cast(Mapping[str, object], raw_bounds)
    values: list[object] = [bounds.get(key) for key in ("x", "y", "width", "height")]
    if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in values):
        raise DriverRefused("cua-driver window has no bounds; nothing was sent.", "no_frame")
    x, y, w, h = (float(v) for v in values if isinstance(v, int | float))
    if w <= 0 or h <= 0:
        raise DriverRefused("cua-driver gave a window of no size; nothing was sent.", "no_frame")
    return CuaFrame((x, y, w, h), width)


def pixel_of(point: tuple[float, float], frame: CuaFrame) -> tuple[int, int]:
    """A screen point in the capture's pixels, where the driver reads x and y."""
    x, y, width, height = frame.bounds
    if not (x <= point[0] < x + width and y <= point[1] < y + height):
        raise DriverRefused("Outside the captured window; nothing was sent.", "outside_window")
    scale = frame.width_px / width
    return round((point[0] - x) * scale), round((point[1] - y) * scale)


def result_of(payload: Mapping[str, object]) -> tuple[str, str | None, str | None, str | None]:
    """A tool answer's text, route, effect and refusal code."""
    content = payload.get("content")
    texts: list[str] = []
    if isinstance(content, list):
        for raw_part in cast(list[object], content):
            if isinstance(raw_part, Mapping):
                part = cast(Mapping[str, object], raw_part)
                if isinstance(part.get("text"), str):
                    texts.append(str(part["text"]))
    structured = payload.get("structuredContent")
    facts: Mapping[str, object] = (
        cast(Mapping[str, object], structured) if isinstance(structured, Mapping) else {}
    )
    route, effect, code = (facts.get(k) for k in ("route", "effect", "code"))
    return (" ".join(" ".join(texts).split()),
            route if isinstance(route, str) else None,
            effect if isinstance(effect, str) else None,
            code if isinstance(code, str) else None)  # fmt: skip


def version_of(manifest_json: str) -> str:
    """The version ``cua-driver manifest`` reports."""
    try:
        parsed: object = json.loads(manifest_json)
    except json.JSONDecodeError:
        raise CuaUnavailable("cua-driver's manifest is not JSON") from None
    version: object = (cast(Mapping[str, object], parsed).get("binary_version")
                       if isinstance(parsed, Mapping) else None)  # fmt: skip
    if not isinstance(version, str):
        raise CuaUnavailable("cua-driver's manifest names no version")
    return version


def refusal_of(team: str | None, version: str | None) -> str | None:
    """Why the driver found is not used: signer first, then version.
    Only a wrong version names the install command. Team and version
    are driver-reported, so only plain tokens are shown."""
    if team != TEAM_ID:
        return f"cua-driver is not signed by Cua AI (team {TEAM_ID}); team {safe_token(team)}"
    if version != PINNED_VERSION:
        return (
            f"cua-driver {safe_token(version)} is installed and Max is measured with "
            f"{PINNED_VERSION} only; install that one: {INSTALL_COMMAND}"
        )
    return None


def session_ended(text: str) -> bool:
    """Whether our session had ended: nothing was sent; start_session revives it."""
    return f"session '{SESSION}' has ended" in text


def child_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Driver env: ours minus secrets/``MAX_*``, embedded, telemetry off."""
    source = os.environ if environ is None else environ
    kept = {
        name: value
        for name, value in source.items()
        if not name.upper().startswith("MAX_") and not hides_secret(name, value)
    }
    return {**kept, "CUA_DRIVER_EMBEDDED": "1",
            "CUA_DRIVER_RS_TELEMETRY_ENABLED": "false",
            "CUA_DRIVER_RS_UPDATE_CHECK": "0"}  # fmt: skip
