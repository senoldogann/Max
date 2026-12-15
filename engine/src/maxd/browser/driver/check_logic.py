"""The human check as pure logic: probe findings into checks, and checks into
an outcome. No Playwright here: the adapter in ``check`` runs the probe and
the press, and this module decides what a read means.
"""

from dataclasses import dataclass, field
from typing import Literal, cast

from playwright.async_api import Frame

from maxd.vault.redaction import keep_head

CheckResult = Literal["passed", "challenge", "unreadable", "none", "unfinished"]

# A frame whose address says it is a widget of someone else's.
_WIDGET_KINDS: tuple[str, ...] = ("hcaptcha", "recaptcha", "turnstile")


@dataclass(frozen=True)
class CheckBox:
    """A box in CSS pixels of the main frame's viewport."""

    x: float
    y: float
    width: float
    height: float

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.width / 2, self.y + self.height / 2)

    def words(self) -> str:
        return f"{self.x:.0f},{self.y:.0f} {self.width:.0f}x{self.height:.0f}"

    def clipped(self, width: float, height: float) -> "CheckBox | None":
        left = max(0.0, self.x)
        top = max(0.0, self.y)
        right = min(width, self.x + self.width)
        bottom = min(height, self.y + self.height)
        if right - left < 1 or bottom - top < 1:
            return None
        return CheckBox(left, top, right - left, bottom - top)


@dataclass(frozen=True)
class Check:
    """One part of a human check as the page draws it now."""

    kind: str
    role: str
    box: CheckBox
    text: str = ""
    state: str = ""
    cols: int = 0
    rows: int = 0
    # The frame whose probe found it and where that frame's viewport sits in
    # the main frame's. Not part of what a check is, so they do not compare.
    frame: Frame | None = field(default=None, compare=False, repr=False)
    offset: tuple[float, float] = field(default=(0.0, 0.0), compare=False, repr=False)

    @property
    def passed(self) -> bool:
        return self.state in ("checked", "set")


@dataclass(frozen=True)
class Reading:
    """One read of the page: its viewport, the checks in it, and whether a
    frame that matters could not be read. ``unreadable`` set with empty
    ``checks`` says nothing: an unreadable page is not a cleared one."""

    viewport: dict[str, float]
    checks: tuple[Check, ...]
    unreadable: bool = False


@dataclass(frozen=True)
class CheckOutcome:
    """What one ``browser_check`` call comes to, and what was tried."""

    result: CheckResult
    kind: str
    role: str
    box: CheckBox | None
    text: str
    seconds: float
    did: tuple[str, ...] = ()
    note: str = ""
    cols: int = 0
    rows: int = 0
    verify: CheckBox | None = None
    crop: bytes | None = None
    crop_box: CheckBox | None = None
    unreadable: bool = False
    attempts: int = 0


def _as_float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0.0
    return float(value)


def _box_of(value: object) -> CheckBox | None:
    if not isinstance(value, list | tuple):
        return None
    items: list[object] = cast(list[object], value)
    if len(items) < 4:
        return None
    left, top, width, height = (_as_float(part) for part in items[:4])
    if width < 1 or height < 1:
        return None
    return CheckBox(x=left, y=top, width=width, height=height)


def check_from_finding(
    item: object, offset_x: float, offset_y: float, frame: Frame | None = None
) -> Check | None:
    """One probe finding as a check, moved into main-frame pixels."""
    if not isinstance(item, dict):
        return None
    finding: dict[str, object] = cast(dict[str, object], item)
    box = _box_of(finding.get("box"))
    role = finding.get("role")
    if box is None or not isinstance(role, str):
        return None
    text = finding.get("text")
    state = finding.get("state")
    kind = finding.get("kind")
    return Check(
        kind=kind if isinstance(kind, str) else "",
        role=role,
        box=CheckBox(x=box.x + offset_x, y=box.y + offset_y, width=box.width, height=box.height),
        text=text if isinstance(text, str) else "",
        state=state if isinstance(state, str) else "",
        cols=int(_as_float(finding.get("cols"))),
        rows=int(_as_float(finding.get("rows"))),
        frame=frame,
        offset=(offset_x, offset_y),
    )


def front_check(checks: tuple[Check, ...]) -> Check | None:
    """What stands in front of the page: a challenge that opened, a button to
    hold, a checkbox to press, a page that is still checking, or a check that
    already passed. A widget someone else draws comes before a page's own
    words; a block or a login wall only stands in front when no check does."""
    for kinded in (True, False):
        for role in ("challenge", "hold", "checkbox", "wait"):
            for check in checks:
                if check.role != role or (role == "checkbox" and check.passed):
                    continue
                if (check.kind in _WIDGET_KINDS) is kinded:
                    return check
    for check in checks:
        if check.passed:
            return check
    for check in checks:
        if check.role == "widget":
            return check
    for check in checks:
        if check.role in ("blocked", "login"):
            return check
    return None


def checks_passed(checks: tuple[Check, ...]) -> bool:
    return any(check.passed for check in checks)


def checks_cleared(checks: tuple[Check, ...]) -> bool:
    """Whether nothing of the check is left on the page."""
    return not any(
        check.role in ("challenge", "hold", "wait", "widget", "blocked", "login")
        or (check.role == "checkbox" and not check.passed)
        for check in checks
    )


def reading_settled(reading: Reading) -> bool:
    return checks_cleared(reading.checks) and not reading.unreadable


def decide_after(checks: tuple[Check, ...], unreadable: bool, attempts_left: int) -> str | None:
    """What a read after a press comes to: ``challenge`` when a grid opened,
    ``passed`` when the check cleared on a read that saw the whole page,
    ``unreadable`` when the page could not be read, ``unfinished`` when no
    attempt is left, or ``None`` when the check is still there to retry."""
    front = front_check(checks)
    if front is not None and front.role == "challenge":
        return "challenge"
    if checks_passed(checks) or (checks_cleared(checks) and not unreadable):
        return "passed"
    if unreadable:
        return "unreadable"
    return "unfinished" if attempts_left <= 0 else None


def press_point(check: Check) -> tuple[float, float]:
    """Where a check is pressed: the middle of a checkbox or a button, the
    checkbox's place at the left of a widget whose inside could not be read."""
    if check.role == "widget":
        return (
            check.box.x + min(30.0, check.box.width / 2),
            check.box.y + check.box.height / 2,
        )
    return check.box.center


def counterpart(checks: tuple[Check, ...], front: Check) -> Check | None:
    """The check now that is the one read before: of its kind and role, the
    nearest to where it was."""
    same = [one for one in checks if one.kind == front.kind and one.role == front.role]
    if not same:
        return None
    cx, cy = front.box.center
    return min(same, key=lambda one: (one.box.center[0] - cx) ** 2 + (one.box.center[1] - cy) ** 2)


def boxes_still(one: CheckBox, other: CheckBox) -> bool:
    return abs(one.x - other.x) <= 2.0 and abs(one.y - other.y) <= 2.0


def boxes_near(one: CheckBox, other: CheckBox) -> bool:
    return abs(one.x - other.x) < 12.0 and abs(one.y - other.y) < 12.0


def verify_box(checks: tuple[Check, ...]) -> CheckBox | None:
    return next((one.box for one in checks if one.role == "verify"), None)


def make_outcome(
    result: CheckResult,
    check: Check | None,
    seconds: float,
    did: tuple[str, ...] = (),
    note: str = "",
    cols: int = 0,
    rows: int = 0,
    verify: CheckBox | None = None,
    crop: tuple[bytes, CheckBox] | None = None,
    unreadable: bool = False,
    attempts: int = 0,
) -> CheckOutcome:
    return CheckOutcome(
        result=result,
        kind=check.kind if check is not None else "",
        role=check.role if check is not None else "",
        box=check.box if check is not None else None,
        text=check.text if check is not None else "",
        seconds=seconds,
        did=did,
        note=note,
        cols=cols,
        rows=rows,
        verify=verify,
        crop=crop[0] if crop is not None else None,
        crop_box=crop[1] if crop is not None else None,
        unreadable=unreadable,
        attempts=attempts,
    )


#: Most characters of the name of what covers a check.
NAME_CHARS = 60


def covering_name(raw: object) -> str:
    """The name of what covers a check, as the model reads it in the check's note.

    Cut with :func:`keep_head`, never by slicing, and marked cut when the page
    script already cut its text (a NUL ends it): a filled value across either
    cut is then dropped by the run's redaction instead of shown in part (task
    639, fourth review of PR #565).
    """
    text = str(raw)
    return keep_head(text.replace("\0", ""), NAME_CHARS, "\0" in text) or "an unknown element"


def _box_text(box: CheckBox | None) -> str:
    return f"box={box.words()}" if box is not None else "box=?"


def render_check(outcome: CheckOutcome) -> str:
    """The outcome as text the model can act on."""
    tried = f" Tried: {'; '.join(outcome.did)}." if outcome.did else ""
    match outcome.result:
        case "passed":
            return (
                f"passed: the human check is passed ({outcome.note}).{tried} "
                "Look again to see the page now."
            )
        case "challenge":
            tiles = (
                f"{outcome.cols}x{outcome.rows} tiles" if outcome.cols and outcome.rows else "tiles"
            )
            verify = f" Verify button at {_box_text(outcome.verify)}." if outcome.verify else ""
            return (
                f"challenge: a picture grid is showing at {_box_text(outcome.box)} ({tiles})."
                f"{verify}{tried} Press the tiles at their pixels, then call browser_check again."
            )
        case "unreadable":
            return f"unreadable: the page could not be read, look at it.{tried}"
        case "none":
            return "none: no human check is showing on this page."
        case "unfinished":
            return (
                f"unfinished: {outcome.note}.{tried} The tab is left open; "
                f"the check is at {_box_text(outcome.box)}. Look at it."
            )


__all__ = [
    "Check",
    "CheckBox",
    "CheckOutcome",
    "CheckResult",
    "Reading",
    "boxes_near",
    "boxes_still",
    "check_from_finding",
    "checks_cleared",
    "checks_passed",
    "counterpart",
    "decide_after",
    "front_check",
    "make_outcome",
    "press_point",
    "reading_settled",
    "render_check",
    "verify_box",
]
