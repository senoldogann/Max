"""The human check in front of a page, found and, where a press can pass it, passed.

Mechanics follow Dot's ``human_check`` (``senoldogann/Dot`` at ``f220a1e``):
probe every frame, press with ``page.mouse`` at the frame-corrected CSS
pixel, poll every 120 ms until the widget clears, hold a "Press & Hold"
button down (one 1 px nudge) for at most 6 s. What differs is the end
state, which is this module's own: a picture grid that is already showing
when the tool is called is handed over at once as ``unfinished`` (the owner
keeps the puzzles); a grid that opens after a press comes back as
``challenge`` with its box, tile count, Verify box and a 2x crop, so the
model can press the tiles and call again. A press is tried at most three
times in one call: the call's ``timeout_s`` is split evenly across the
attempts, and nothing is retried after the third. A page that could not be
read is never a page that passed.

The pure logic lives in ``check_logic``, the probe scripts in
``check_probe`` and the page reads in ``check_scan``; this module is the
press and the attempt loop. The gate is not consulted here: the caller
approves one (kind, role) up front and passes a ``live`` callable that is
re-checked before every press.
"""

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame, Page

from maxd.browser.driver.check_logic import (
    Check,
    CheckOutcome,
    Reading,
    boxes_near,
    boxes_still,
    checks_passed,
    counterpart,
    decide_after,
    front_check,
    make_outcome,
    press_point,
    reading_settled,
    verify_box,
)
from maxd.browser.driver.check_probe import FRAME_ON_TOP_SCRIPT, UNDER_SCRIPT
from maxd.browser.driver.check_scan import (
    crop_check,
    find_checks,
    frame_offset,
    poll_checks,
    wait_cleared,
)
from maxd.browser.driver.types import BrowserDriverError

_PROBE_TIMEOUT_S = 2.0
_POLL_S = 0.12
_HOLD_MOST_S = 6.0
_BOX_SLACK_PX = 6.0
_NAME_CHARS = 60
_SETTLE_READS = 6
_MAX_ATTEMPTS = 3

_HOLD_WORDS: re.Pattern[str] = re.compile(r"press\s*(?:&|and)\s*hold|hold", re.IGNORECASE)


class CheckRefusedError(BrowserDriverError):
    """The gate refused the press, or the run ended before it."""

    code = "check_refused"


@dataclass(frozen=True)
class _Press:
    """A check as it stands just before it is pressed, and the pixel it is pressed at."""

    check: Check
    point: tuple[float, float]


async def _covered_by(check: Check, point: tuple[float, float]) -> str:
    """What stands over ``point`` instead of the check, named; ``""`` when the
    pixel is the check's own. The frame the check lives in is asked what is
    on top there, and so is every document its ``<iframe>`` sits in up to the
    page's, where the ``<iframe>`` itself must be on top."""
    frame: Frame | None = check.frame
    if frame is None:
        return "an unknown element"
    x, y = point
    try:
        left, top = check.box.x - check.offset[0], check.box.y - check.offset[1]
        covering: object = await asyncio.wait_for(
            frame.evaluate(
                UNDER_SCRIPT,
                [
                    x - check.offset[0],
                    y - check.offset[1],
                    left,
                    top,
                    check.box.width,
                    check.box.height,
                    _BOX_SLACK_PX,
                ],
            ),
            _PROBE_TIMEOUT_S,
        )
        if covering != "":
            return str(covering)[:_NAME_CHARS] or "an unknown element"
        while frame.parent_frame is not None:
            parent: Frame = frame.parent_frame
            parent_offset: tuple[float, float] | None = await frame_offset(parent)
            if parent_offset is None:
                return "a frame that is not drawn"
            element = await frame.frame_element()
            over: object = await asyncio.wait_for(
                element.evaluate(FRAME_ON_TOP_SCRIPT, [x - parent_offset[0], y - parent_offset[1]]),
                _PROBE_TIMEOUT_S,
            )
            if over != "":
                return str(over)[:_NAME_CHARS] or "an unknown element"
            frame = parent
    except (PlaywrightError, TimeoutError):
        return "something that could not be read"
    return ""


async def _confirm_press(
    page: Page, front: Check, watched: set[Frame]
) -> tuple[_Press | None, Reading, str]:
    """Read the page again just before a press: the check must be where it was
    read, or settled in a new place, and be the element under the pixel.
    Returns what to press, or ``None`` with the reading and why not."""
    reading: Reading = await find_checks(page, watched)
    if checks_passed(reading.checks):
        return (None, reading, "it passed before it was pressed")
    now: Check | None = counterpart(reading.checks, front)
    reads: int = 0
    while now is not None and not boxes_still(now.box, front.box):
        reads += 1
        if reads > _SETTLE_READS:
            return (None, reading, "it kept moving, so nothing was pressed")
        await asyncio.sleep(_POLL_S)
        reading = await find_checks(page, watched)
        if checks_passed(reading.checks):
            return (None, reading, "it passed before it was pressed")
        before: Check = now
        now = counterpart(reading.checks, front)
        if now is not None and boxes_still(now.box, before.box):
            break
    if now is None:
        return (None, reading, "it was gone before it was pressed")
    point: tuple[float, float] = press_point(now)
    covering: str = await _covered_by(now, point)
    if covering:
        return (None, reading, f"{covering!r} is over it, so nothing was pressed")
    return (_Press(now, point), reading, "")


async def _hold(
    page: Page, press: _Press, until: float, watched: set[Frame]
) -> tuple[float, str, Reading]:
    """Press the button, hold it until the page says it took it, and let go.
    Returns how long it was held, what told the hold to end, and the reading
    after it."""
    check: Check = press.check
    x, y = press.point
    limit: float = min(until, time.monotonic() + _HOLD_MOST_S)
    started: float = time.monotonic()
    note: str = "it was held as long as it may be"
    jiggled: bool = False
    await page.mouse.move(x, y)
    await page.mouse.down()
    try:
        while time.monotonic() < limit:
            await asyncio.sleep(_POLL_S)
            if not jiggled and time.monotonic() - started > 0.35:
                # A widget that watches the pointer for a move while it is down sees one.
                await page.mouse.move(x + 1, y + 1)
                jiggled = True
            reading: Reading = await find_checks(page, watched)
            now = next(
                (
                    one
                    for one in reading.checks
                    if one.role == "hold" and boxes_near(one.box, check.box)
                ),
                None,
            )
            if now is None:
                if reading.unreadable:
                    continue
                note = "the button went away"
                break
            if now.passed or not _HOLD_WORDS.search(now.text):
                note = "the button stopped asking to be held"
                break
    finally:
        held: float = time.monotonic() - started
        await page.mouse.up()
    return (held, note, await poll_checks(page, until, watched))


async def _hold_attempt(
    page: Page,
    press: _Press,
    until: float,
    watched: set[Frame],
    started: float,
    did: list[str],
    attempts: int,
) -> tuple[CheckOutcome | None, Check]:
    """One hold attempt: the outcome when it ends the call, or ``None`` with
    the check to press again."""
    check: Check = press.check
    held, note, held_after = await _hold(page, press, until, watched)
    did.append(f"held it {held:.1f} s at {check.box.words()}")
    seconds = time.monotonic() - started
    if checks_passed(held_after.checks) or reading_settled(held_after):
        return (make_outcome("passed", check, seconds, tuple(did), note, attempts=attempts), check)
    if held_after.unreadable:
        return (
            make_outcome(
                "unreadable", check, seconds, tuple(did), note, unreadable=True, attempts=attempts
            ),
            check,
        )
    front = counterpart(held_after.checks, check) or check
    if attempts >= _MAX_ATTEMPTS:
        crop = await crop_check(page, front.box, held_after.viewport)
        return (
            make_outcome(
                "unfinished",
                front,
                seconds,
                tuple(did),
                f"{note} and the check is still there",
                crop=crop,
                attempts=attempts,
            ),
            front,
        )
    return (None, front)


async def _read_after(
    page: Page,
    check: Check,
    reading: Reading,
    started: float,
    did: tuple[str, ...],
    attempts: int,
    attempts_left: int,
    passed_note: str,
    unfinished_note: str,
) -> CheckOutcome | None:
    """What a read after a press comes to, or ``None`` when the check is still
    there and an attempt is left. A challenge that opened comes back with its
    picture; a page that could not be read never comes back as passed."""
    decision = decide_after(reading.checks, reading.unreadable, attempts_left)
    if decision is None:
        return None
    seconds = time.monotonic() - started
    after: Check | None = front_check(reading.checks)
    if decision == "challenge" and after is not None:
        crop = await crop_check(page, after.box, reading.viewport)
        return make_outcome(
            "challenge",
            after,
            seconds,
            did,
            cols=after.cols,
            rows=after.rows,
            verify=verify_box(reading.checks),
            crop=crop,
            attempts=attempts,
        )
    if decision == "passed":
        return make_outcome("passed", check, seconds, did, passed_note, attempts=attempts)
    if decision == "unreadable":
        shown = after or check
        return make_outcome(
            "unreadable",
            shown,
            seconds,
            did,
            "" if did else unfinished_note,
            unreadable=True,
            attempts=attempts,
        )
    shown = after or check
    crop = await crop_check(page, shown.box, reading.viewport)
    return make_outcome(
        "unfinished",
        shown,
        seconds,
        did,
        f"{unfinished_note} after three attempts",
        crop=crop,
        attempts=attempts,
    )


async def _entry(
    page: Page,
    reading: Reading,
    started: float,
    timeout_s: float,
    authorized: tuple[str, str] | None,
) -> tuple[CheckOutcome | None, Check | None]:
    """What the first read comes to without a press, or ``(None, front)``
    when a press is the next step. A grid, a block and a login wall are
    handed over at once; a page already working its own check is waited on."""
    front: Check | None = front_check(reading.checks)
    seconds = time.monotonic() - started
    if front is None:
        if reading.unreadable:
            return (
                make_outcome(
                    "unreadable",
                    None,
                    seconds,
                    note="could not read the page, look at it",
                    unreadable=True,
                ),
                None,
            )
        return (make_outcome("none", None, seconds), None)
    if front.passed:
        return (
            make_outcome("passed", front, seconds, note="the page already says it passed"),
            None,
        )
    if front.role == "challenge":
        crop = await crop_check(page, front.box, reading.viewport)
        return (
            make_outcome(
                "unfinished",
                front,
                seconds,
                note="a picture grid is showing",
                cols=front.cols,
                rows=front.rows,
                verify=verify_box(reading.checks),
                crop=crop,
            ),
            None,
        )
    if front.role in ("blocked", "login"):
        crop = await crop_check(page, front.box, reading.viewport)
        note = (
            "the page says it is blocked" if front.role == "blocked" else "a login wall is showing"
        )
        return (make_outcome("unfinished", front, seconds, note=note, crop=crop), None)
    if front.role == "wait":
        waited: bool = await wait_cleared(page, timeout_s)
        return (
            make_outcome(
                "passed" if waited else "unfinished",
                front,
                time.monotonic() - started,
                ("waited for the page's own check to clear",),
                "the page went on" if waited else "the page is still checking",
            ),
            None,
        )
    if authorized is not None and (front.kind, front.role) != authorized:
        return (
            make_outcome(
                "unfinished", front, seconds, note="the check changed before it was pressed"
            ),
            None,
        )
    return (None, front)


async def pass_human_check(
    page: Page,
    timeout_s: float,
    authorized: tuple[str, str] | None = None,
    live: Callable[[], bool] | None = None,
) -> CheckOutcome:
    """Find the human check in front of the page and pass the part of it a
    press can pass. ``authorized`` is the (kind, role) the gate approved for
    pressing; a check that changed into something else is not pressed.
    ``live`` is re-checked before every press, so a run that ended or a
    policy that flipped to Block stops the call without pressing."""
    started: float = time.monotonic()
    deadline: float = started + timeout_s
    watched: set[Frame] = set()
    reading: Reading = await find_checks(page, watched)
    outcome, front = await _entry(page, reading, started, timeout_s, authorized)
    if outcome is not None or front is None:
        return (
            outcome
            if outcome is not None
            else make_outcome("none", None, time.monotonic() - started)
        )
    attempts = 0
    did: list[str] = []
    last: Reading = reading
    while attempts < _MAX_ATTEMPTS:
        if time.monotonic() >= deadline:
            break
        attempts += 1
        attempt_until = min(deadline, time.monotonic() + timeout_s / _MAX_ATTEMPTS)
        press, latest, why = await _confirm_press(page, front, watched)
        last = latest
        if press is None:
            outcome = await _read_after(
                page,
                front,
                latest,
                started,
                tuple(did),
                attempts,
                _MAX_ATTEMPTS - attempts,
                "it cleared",
                why,
            )
            if outcome is not None:
                return outcome
            front = counterpart(latest.checks, front) or front
            continue
        check: Check = press.check
        if authorized is not None and (check.kind, check.role) != authorized:
            return make_outcome(
                "unfinished",
                check,
                time.monotonic() - started,
                tuple(did),
                "the check changed before it was pressed",
                attempts=attempts,
            )
        if live is not None and not live():
            raise CheckRefusedError("This run has ended. The action was not taken.")
        if check.role == "hold":
            outcome, front = await _hold_attempt(
                page, press, attempt_until, watched, started, did, attempts
            )
            if outcome is not None:
                return outcome
            continue
        point: tuple[float, float] = press.point
        await page.mouse.click(point[0], point[1])
        did.append(f"pressed the check at {point[0]:.0f},{point[1]:.0f}")
        after = await poll_checks(page, attempt_until, watched)
        last = after
        outcome = await _read_after(
            page,
            check,
            after,
            started,
            tuple(did),
            attempts,
            _MAX_ATTEMPTS - attempts,
            "it cleared",
            "it did not clear",
        )
        if outcome is not None:
            return outcome
        front = counterpart(after.checks, check) or front
    crop = await crop_check(page, front.box, last.viewport)
    return make_outcome(
        "unfinished",
        front,
        time.monotonic() - started,
        tuple(did),
        "it did not clear",
        crop=crop,
        attempts=attempts,
    )
