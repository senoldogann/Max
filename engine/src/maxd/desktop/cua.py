"""cua-driver, the background input driver (task 609).

Steps that would take the owner's pointer or keyboard can go to the
target app's window through cua-driver in the background, leaving the
pointer and the front app alone. Only the pinned version, signed by Cua
AI, is used: another version or signer is refused, as its tools may have
changed. Max never installs it; :data:`INSTALL_COMMAND` is only ever
printed in a reason, never executed.

Max starts the driver as its own child in the embedded mode its makers
document for a host app (``serve --embedded --no-overlay --socket`` on a
private socket, then the ``mcp`` proxy speaking line-delimited JSON-RPC),
so macOS answers its Accessibility and Screen Recording checks with
Max's own grants. Its telemetry and update check are switched off, and
its environment carries no secret and no ``MAX_*`` variable.

Pure builders and parsers first, then the adapter that runs it. Adapted
from Dot's measured driver core.
"""

import json
import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

from maxd.desktop.service import DesktopError
from maxd.shell.env_filter import hides_secret

#: The version measured for this use, and the team that signs its releases.
PINNED_VERSION = "0.28.2"
TEAM_ID = "YCK386LBJ7"
#: Where cua-driver's installer puts it.
DEFAULT_PATH = "/Applications/CuaDriver.app/Contents/MacOS/cua-driver"
#: The pinned release, installed by cua-driver's own installer without
#: wiring it into other agents. Printed for the owner, never run by Max.
INSTALL_COMMAND = (
    "curl -fsSL https://cua.ai/driver/install.sh | "
    "CUA_DRIVER_RS_VERSION=0.28.2 bash -s -- --no-connect --no-test"
)
#: The driver session label every call repeats.
SESSION = "max"
START_TIMEOUT_S = 15.0
#: codesign reads the whole bundle; it took 4 to 8 s on the owner's Mac.
CHECK_TIMEOUT_S = 60.0
CALL_TIMEOUT_S = 60.0
#: Pixels of scroll one wheel notch moves, and the most notches per call.
PX_PER_NOTCH = 20
MAX_NOTCHES = 50
#: Characters per type_text call, so a stop lands within one piece.
TEXT_CHUNK_CHARS = 100
#: The keys press_key names, in Max's key vocabulary where they differ:
#: Max's backspace is the driver's delete; Max's delete (forward delete)
#: and the symbol keys are not named by the driver at all.
KEYS = frozenset(
    {
        "return", "tab", "escape", "up", "down", "left", "right", "space",
        "delete", "home", "end", "pageup", "pagedown",
        *(f"f{n}" for n in range(1, 13)),
        *"abcdefghijklmnopqrstuvwxyz0123456789",
    }
)  # fmt: skip
_MODIFIERS = {"cmd": "cmd", "shift": "shift", "alt": "alt", "opt": "alt", "ctrl": "ctrl"}

type Arguments = Mapping[str, object]


class CuaUnavailable(Exception):
    """The driver at a path cannot be checked or is not there; ``reason`` says why."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class DriverRefused(DesktopError):
    """The driver refused a call before sending anything of it.

    Its answer's effect is ``"refused"``: the target app cannot take the
    step in the background. ``code`` is the driver's name for why. Only
    this refusal may fall back to another path; nothing was sent.
    """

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


# ------------------------------------------------------------ pure builders


def capture_args(
    pid: int, window_id: int, width: float, height: float, screenshot_path: str
) -> dict[str, object]:
    """A capture of the window alone, about a pixel per point; it sets the
    frame the driver reads the next step's x and y in."""
    return {
        "pid": pid,
        "window_id": window_id,
        "include_accessibility_tree": False,
        "max_dimension": max(1, round(max(width, height))),
        "screenshot_out_file": screenshot_path,
        "session": SESSION,
    }


def click_args(pid: int, window_id: int, x: int, y: int) -> dict[str, object]:
    return {
        "pid": pid, "window_id": window_id, "x": x, "y": y,
        "button": "left", "count": 1,
        "delivery_mode": "background", "session": SESSION,
    }  # fmt: skip


def type_args(pid: int, window_id: int, text: str) -> dict[str, object]:
    return {
        "pid": pid, "window_id": window_id, "text": text,
        "delivery_mode": "background", "session": SESSION,
    }  # fmt: skip


def key_args(pid: int, window_id: int, key: str, modifiers: Sequence[str]) -> dict[str, object]:
    return {
        "pid": pid, "window_id": window_id, "key": key,
        "modifiers": list(modifiers),
        "delivery_mode": "background", "session": SESSION,
    }  # fmt: skip


def scroll_args(pid: int, window_id: int, x: int, y: int, delta: int) -> dict[str, object]:
    """A scroll of ``delta`` pixels; a negative delta scrolls down, as the
    pid-targeted wheel event's does."""
    return {
        "pid": pid, "window_id": window_id, "x": x, "y": y,
        "direction": "down" if delta < 0 else "up",
        "amount": notches_of(abs(delta)), "by": "line",
        "delivery_mode": "background", "session": SESSION,
    }  # fmt: skip


def notches_of(px: int) -> int:
    """Wheel notches for ``px`` pixels of scroll, clamped to 1..50."""
    return max(1, min(MAX_NOTCHES, round(px / PX_PER_NOTCH)))


def chunks_of(text: str, size: int = TEXT_CHUNK_CHARS) -> list[str]:
    return [text[start : start + size] for start in range(0, len(text), size)]


def cua_key(value: str) -> tuple[str, tuple[str, ...]] | None:
    """A Max chord as the driver's key and modifiers, or ``None`` when the
    driver does not name that key or modifier; never guessed."""
    parts = value.lower().split("+")
    modifiers = tuple(_MODIFIERS.get(part, "") for part in parts[:-1])
    key = "delete" if parts[-1] == "backspace" else parts[-1]
    if not all(modifiers) or key not in KEYS or parts[-1] == "delete":
        return None
    return key, modifiers


# ------------------------------------------------------------- pure parsers


def frame_of(structured: Mapping[str, object]) -> CuaFrame:
    """The pixel frame of a capture's structured answer."""
    raw_bounds, width = structured.get("window_bounds"), structured.get("screenshot_width")
    if (
        not isinstance(raw_bounds, Mapping)
        or isinstance(width, bool)
        or not isinstance(width, int)
        or width <= 0
    ):
        raise DesktopError("cua-driver gave no pixel frame for the window; nothing was sent.")
    bounds = cast(Mapping[str, object], raw_bounds)
    values: list[object] = [bounds.get(key) for key in ("x", "y", "width", "height")]
    if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in values):
        raise DesktopError("cua-driver gave a window without bounds; nothing was sent.")
    x, y, w, h = (float(v) for v in values if isinstance(v, int | float))
    if w <= 0 or h <= 0:
        raise DesktopError("cua-driver gave a window of no size; nothing was sent.")
    return CuaFrame((x, y, w, h), width)


def pixel_of(point: tuple[float, float], frame: CuaFrame) -> tuple[int, int]:
    """A screen point in the capture's pixels, where the driver reads x and y."""
    x, y, width, height = frame.bounds
    if not (x <= point[0] < x + width and y <= point[1] < y + height):
        raise DesktopError("The point is outside the captured window; nothing was sent.")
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
    route, effect, code = facts.get("route"), facts.get("effect"), facts.get("code")
    return (
        " ".join(" ".join(texts).split()),
        route if isinstance(route, str) else None,
        effect if isinstance(effect, str) else None,
        code if isinstance(code, str) else None,
    )


def version_of(manifest_json: str) -> str:
    """The version ``cua-driver manifest`` reports."""
    try:
        parsed: object = json.loads(manifest_json)
    except json.JSONDecodeError:
        raise CuaUnavailable("cua-driver's manifest is not JSON") from None
    version: object = (
        cast(Mapping[str, object], parsed).get("binary_version")
        if isinstance(parsed, Mapping)
        else None
    )
    if not isinstance(version, str):
        raise CuaUnavailable("cua-driver's manifest names no version")
    return version


def team_of(codesign_stderr: str) -> str | None:
    """The TeamIdentifier ``codesign -dv`` reports; ``None`` when unsigned."""
    for line in codesign_stderr.splitlines():
        if line.startswith("TeamIdentifier="):
            team = line.removeprefix("TeamIdentifier=").strip()
            return None if team in ("", "not set") else team
    return None


def refusal_of(team: str | None, version: str | None) -> str | None:
    """Why the driver found is not used: signer first, then version.

    Only a wrong version names the install command; a wrong signer is
    never answered with a command to run.
    """
    if team != TEAM_ID:
        return f"cua-driver is not signed by Cua AI (team {TEAM_ID}); its team is {team}"
    if version != PINNED_VERSION:
        return (
            f"cua-driver {version} is installed and Max is measured with "
            f"{PINNED_VERSION} only; install that one: {INSTALL_COMMAND}"
        )
    return None


def session_ended(text: str) -> bool:
    """Whether the driver rejected a call because our session had ended:
    nothing of it was sent, and only start_session brings the label back."""
    return f"session '{SESSION}' has ended" in text


def child_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The driver's environment: ours minus secrets and ``MAX_*`` variables,
    embedded mode, telemetry and update check off."""
    source = os.environ if environ is None else environ
    kept = {
        name: value
        for name, value in source.items()
        if not name.upper().startswith("MAX_") and not hides_secret(name, value)
    }
    return {
        **kept,
        "CUA_DRIVER_EMBEDDED": "1",
        "CUA_DRIVER_RS_TELEMETRY_ENABLED": "false",
        "CUA_DRIVER_RS_UPDATE_CHECK": "0",
    }


# --------------------------------------------------------- the binary on disk

#: Runs one check command; injected so unit tests never exec codesign.
type Runner = Callable[
    [list[str], float, dict[str, str] | None], "subprocess.CompletedProcess[str]"
]


def _run(
    command: list[str], timeout_s: float, env: dict[str, str] | None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, capture_output=True, text=True, timeout=timeout_s, check=False, env=env
    )


def _signed_path(path: Path) -> Path:
    """What carries the signature: the nearest ``.app`` ancestor, else the binary."""
    return next((parent for parent in path.parents if parent.suffix == ".app"), path)


def find_binary(
    path: Path, runner: Runner = _run, timeout_s: float = CHECK_TIMEOUT_S
) -> tuple[str | None, str | None]:
    """The ``(version, team)`` of the driver at ``path``.

    The signature is verified before the binary is ever executed, and the
    version is read only from a binary signed by Cua AI. Raises
    :class:`CuaUnavailable` when it is missing or cannot be checked; a
    wrong signer or version is returned for :func:`refusal_of` to judge.
    """
    if not path.is_file() or not os.access(path, os.X_OK):
        raise CuaUnavailable(
            f"cua-driver is not installed at {path}; install it with: {INSTALL_COMMAND}"
        )
    signed = str(_signed_path(path))
    try:
        verified = runner(["/usr/bin/codesign", "--verify", "--strict", signed], timeout_s, None)
        if verified.returncode != 0:
            return None, None
        report = runner(["/usr/bin/codesign", "-dv", "--verbose=2", signed], timeout_s, None)
        team = team_of(report.stderr)
        if team != TEAM_ID:
            return None, team
        manifest = runner([str(path), "manifest"], timeout_s, child_env())
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CuaUnavailable(f"cua-driver at {path} could not be checked: {error}") from None
    if manifest.returncode != 0:
        raise CuaUnavailable(f"cua-driver at {path} did not report its version")
    return version_of(manifest.stdout), team


def driver_or_why(
    path: Path,
    runner: Runner = _run,
    factory: Callable[[Path], BackgroundDriver] | None = None,
) -> "BackgroundDriver | NoDriver":
    """The driver at ``path``, started, when it is the pinned signed one;
    otherwise why not, running nothing but the check.

    Once the check passes, a start failure raises: the step never falls
    back to the owner's real pointer instead.
    """
    if not path.is_file() or not os.access(path, os.X_OK):
        return NoDriver(
            f"cua-driver is not installed at {path} "
            f"(to install the version Max uses: {INSTALL_COMMAND})"
        )
    try:
        version, team = find_binary(path, runner)
    except CuaUnavailable as error:
        return NoDriver(error.reason)
    if refusal := refusal_of(team, version):
        return NoDriver(refusal)
    if factory is None:
        from maxd.desktop.cua_driver import CuaDriver as factory
    return factory(path)
