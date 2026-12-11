"""Where a human check call ends without another press: the first read of
the page, and the read after each press. The press itself and the attempt
loop live in ``check``; the rules for what a read means live in
``check_logic``.
"""

import time

from playwright.async_api import Page

from maxd.browser.driver.check_logic import (
    Check,
    CheckOutcome,
    Reading,
    decide_after,
    front_check,
    make_outcome,
    verify_box,
)
from maxd.browser.driver.check_scan import crop_check, wait_cleared


async def read_after(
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
    shown = after or check
    if decision == "unreadable":
        return make_outcome(
            "unreadable",
            shown,
            seconds,
            did,
            "" if did else unfinished_note,
            unreadable=True,
            attempts=attempts,
        )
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


async def _handover(page: Page, front: Check, reading: Reading, seconds: float) -> CheckOutcome:
    """A picture grid, a block page or a login wall: handed to the owner with
    its picture, never pressed."""
    crop = await crop_check(page, front.box, reading.viewport)
    if front.role == "challenge":
        return make_outcome(
            "unfinished",
            front,
            seconds,
            note="a picture grid is showing",
            cols=front.cols,
            rows=front.rows,
            verify=verify_box(reading.checks),
            crop=crop,
        )
    note = "the page says it is blocked" if front.role == "blocked" else "a login wall is showing"
    return make_outcome("unfinished", front, seconds, note=note, crop=crop)


async def entry(
    page: Page,
    reading: Reading,
    started: float,
    timeout_s: float,
    authorized: tuple[str, str] | None,
) -> tuple[CheckOutcome | None, Check | None]:
    """What the first read comes to without a press, or ``(None, front)``
    when a press is the next step. A grid, a block and a login wall are
    handed over at once; a page already working its own check is waited on.
    A check the gate did not approve (``authorized`` is ``None``, or names
    another kind or role) is never a press."""
    front: Check | None = front_check(reading.checks)
    seconds = time.monotonic() - started
    if front is None:
        if reading.unreadable:
            note = "could not read the page, look at it"
            return (make_outcome("unreadable", None, seconds, note=note, unreadable=True), None)
        return (make_outcome("none", None, seconds), None)
    if front.passed:
        note = "the page already says it passed"
        return (make_outcome("passed", front, seconds, note=note), None)
    if front.role in ("challenge", "blocked", "login"):
        return (await _handover(page, front, reading, seconds), None)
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
    if authorized is None:
        note = "a check showed up that was not approved, so nothing was pressed"
        return (make_outcome("unfinished", front, seconds, note=note), None)
    if (front.kind, front.role) != authorized:
        note = "the check changed before it was pressed"
        return (make_outcome("unfinished", front, seconds, note=note), None)
    return (None, front)
