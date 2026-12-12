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
read is never a page that passed. The checking tab is brought to the
front before each step, so another run's new tab cannot leave the press
landing on a background tab whose widget resets (task 219).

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

from maxd.browser.driver.check_end import entry, read_after
from maxd.browser.driver.check_logic import (
    Check,
    CheckOutcome,
    Reading,
    boxes_near,
    boxes_still,
    checks_passed,
    counterpart,
    make_outcome,
    press_point,
    reading_settled,
)
from maxd.browser.driver.check_probe import FRAME_ON_TOP_SCRIPT, UNDER_SCRIPT
from maxd.browser.driver.check_scan import (
    READ_GRACE_S,
    crop_check,
    find_checks,
    frame_offset,
    poll_checks,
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


async def _bring_to_front(page: Page) -> None:
    """Make the checking run's tab the front tab before a check step.

    Runs share one headed Chrome: another run opening a tab brings that
    tab to the front and pushes this one to the background, where a
    press-and-hold widget can notice and reset. Playwright has no
    background-tab open, and creating targets over raw CDP would bypass
    its page lifecycle, so the checking tab is brought back to the
    front before each step instead.
    """
    await page.bring_to_front()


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
    page: Page, front: Check, watched: set[Frame], deadline: float
) -> tuple[_Press | None, Reading, str]:
    """Read the page again just before a press: the check must be where it was
    read, or settled in a new place, and be the element under the pixel.
    Returns what to press, or ``None`` with the reading and why not. The
    reads end by ``deadline``, which callers give the poll reads' grace past
    the attempt's end: an attempt that starts late must not report a
    readable page as unreadable."""
    reading: Reading = await find_checks(page, watched, deadline)
    if checks_passed(reading.checks):
        return (None, reading, "it passed before it was pressed")
    now: Check | None = counterpart(reading.checks, front)
    reads: int = 0
    while now is not None and not boxes_still(now.box, front.box):
        reads += 1
        if reads > _SETTLE_READS:
            return (None, reading, "it kept moving, so nothing was pressed")
        await asyncio.sleep(_POLL_S)
        reading = await find_checks(page, watched, deadline)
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
    await _bring_to_front(page)
    await page.mouse.move(x, y)
    await page.mouse.down()
    try:
        while time.monotonic() < limit:
            await asyncio.sleep(_POLL_S)
            if not jiggled and time.monotonic() - started > 0.35:
                # A widget that watches the pointer for a move while it is down sees one.
                await page.mouse.move(x + 1, y + 1)
                jiggled = True
            reading: Reading = await find_checks(page, watched, limit)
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


async def _click_attempt(
    page: Page,
    press: _Press,
    until: float,
    watched: set[Frame],
    started: float,
    did: list[str],
    attempts: int,
) -> tuple[CheckOutcome | None, Check, Reading]:
    """One click attempt: the outcome when it ends the call, or ``None`` with
    the check to press again, and the reading after the click."""
    check: Check = press.check
    x, y = press.point
    await _bring_to_front(page)
    await page.mouse.click(x, y)
    did.append(f"pressed the check at {x:.0f},{y:.0f}")
    after = await poll_checks(page, until, watched)
    outcome = await read_after(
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
    return (outcome, counterpart(after.checks, check) or check, after)


async def pass_human_check(
    page: Page,
    timeout_s: float,
    authorized: tuple[str, str] | None,
    live: Callable[[], bool] | None,
) -> CheckOutcome:
    """Find the human check in front of the page and pass the part of it a
    press can pass. ``authorized`` is the (kind, role) the gate approved for
    pressing; ``None`` means nothing was approved, so nothing is pressed, and
    a check that changed into something else is not pressed either.
    ``live`` is re-checked before every press, so a run that ended or a
    policy that flipped to Block stops the call without pressing."""
    started: float = time.monotonic()
    deadline: float = started + timeout_s
    watched: set[Frame] = set()
    await _bring_to_front(page)
    reading: Reading = await find_checks(page, watched, deadline)
    outcome, front = await entry(page, reading, started, timeout_s, authorized)
    if outcome is not None:
        return outcome
    if front is None or authorized is None:
        return make_outcome("none", None, time.monotonic() - started)
    attempts = 0
    did: list[str] = []
    last: Reading = reading
    while attempts < _MAX_ATTEMPTS and time.monotonic() < deadline:
        attempts += 1
        attempt_until = min(deadline, time.monotonic() + timeout_s / _MAX_ATTEMPTS)
        # Another run may have opened a tab since the last step and
        # pushed this one to the background; front it before reading
        # and pressing again.
        await _bring_to_front(page)
        press, last, why = await _confirm_press(page, front, watched, attempt_until + READ_GRACE_S)
        if press is None:
            left = _MAX_ATTEMPTS - attempts
            outcome = await read_after(
                page, front, last, started, tuple(did), attempts, left, "it cleared", why
            )
            if outcome is not None:
                return outcome
            front = counterpart(last.checks, front) or front
            continue
        if (press.check.kind, press.check.role) != authorized:
            note, seconds = "the check changed before it was pressed", time.monotonic() - started
            return make_outcome(
                "unfinished", press.check, seconds, tuple(did), note, attempts=attempts
            )
        if live is not None and not live():
            raise CheckRefusedError("This run has ended. The action was not taken.")
        if press.check.role == "hold":
            outcome, front = await _hold_attempt(
                page, press, attempt_until, watched, started, did, attempts
            )
        else:
            outcome, front, last = await _click_attempt(
                page, press, attempt_until, watched, started, did, attempts
            )
        if outcome is not None:
            return outcome
    crop = await crop_check(page, front.box, last.viewport)
    seconds = time.monotonic() - started
    return make_outcome(
        "unfinished", front, seconds, tuple(did), "it did not clear", crop=crop, attempts=attempts
    )
