"""Multi-step act: resolve refs, re-validate them, act, settle each step."""

import asyncio
import json
import math
import re
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Protocol

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from maxd.action_identity import TARGET_CHANGED, ActionIdentity, matches_identity
from maxd.browser.driver.cursor import PageCursor
from maxd.browser.driver.identity import focused, form_fields, point_identity
from maxd.browser.driver.secret_guard import (
    key_produces_text,
    refuse_secret_field,
    refuse_secret_press,
)
from maxd.browser.driver.settle import SETTLE_MAX_MS, SETTLE_QUIET_MS, wait_dom_quiet
from maxd.browser.driver.types import (
    ActResult,
    ApprovalTargetChangedError,
    BrowserDriverError,
    ElementRef,
    StaleRefError,
    Step,
    StepResult,
    TargetNotActionableError,
)
from maxd.desktop.escape_stop import input_scope

MAX_STEPS = 10
# Intermediate moves in a drag, so a slider or drag widget sees a path,
# not a teleport from press to release.
DRAG_MOVES = 10
# Text longer than this goes in as one input event, not key by key. It
# never passes through the system clipboard: that would overwrite the
# owner's clipboard and leave the text for the next page to read.
INSERT_OVER_CHARS = 40

#: The steps that announce themselves: Max's pointer moves to their point
#: before the action (task 608). A key press or a wait has no point.
CURSOR_ACTIONS = frozenset({"click", "type", "select", "scroll"})
#: What the cursor's label says for each step that moves it.
CURSOR_LABELS = {
    "click": "click",
    "type": "type",
    "select": "select",
    "scroll": "scroll",
    "click_at": "click",
    "drag_at": "drag",
}

# Refs come from model output: never splice free text into a selector.
_REF_FORMAT: re.Pattern[str] = re.compile(r"^(f\d+)?e\d+$")
# One snapshot element line: role, optional quoted accessible name, ref.
_REF_LINE: re.Pattern[str] = re.compile(
    r'^\s*-\s+(?P<role>[A-Za-z]+)(?:\s+"(?P<name>(?:[^"\\]|\\.)*)")?[^\n]*?'
    r"\[ref=(?P<ref>(?:f\d+)?e\d+)\]"
)


def parse_snapshot_refs(raw: str) -> dict[str, ElementRef]:
    """The ref table of a raw AI aria snapshot: ref to its role and name."""
    refs: dict[str, ElementRef] = {}
    for line in raw.splitlines():
        match = _REF_LINE.match(line)
        if match is None:
            continue
        name = match.group("name")
        refs[match.group("ref")] = ElementRef(
            role=match.group("role"),
            name="" if name is None else _unquote(name),
        )
    return refs


def _unquote(name: str) -> str:
    try:
        return str(json.loads(f'"{name}"'))
    except ValueError:
        return name


def validate_steps(steps: Sequence[Step]) -> None:
    """Reject a malformed batch before anything reaches the page."""
    if not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError(f"act takes 1 to {MAX_STEPS} steps, got {len(steps)}")
    for step in steps:
        _validate_step(step)


def _validate_step(step: Step) -> None:
    match step.action:
        case "click":
            _require(step.ref, "click needs a ref")
        case "type":
            _require(step.ref, "type needs a ref")
            _require(step.text, "type needs text")
        case "press":
            _require(step.key, "press needs a key")
        case "select":
            _require(step.ref, "select needs a ref")
            _require(step.option, "select needs an option")
        case "scroll":
            pass
        case "wait_for":
            _require(step.text, "wait_for needs text")
        case "click_at":
            _require_point(step.x, step.y, "click_at needs x and y")
        case "drag_at":
            _require_point(step.x, step.y, "drag_at needs x and y")
            _require_point(step.to_x, step.to_y, "drag_at needs to_x and to_y")


def _require(value: str | None, message: str) -> str:
    if value is None:
        raise ValueError(message)
    return value


def _require_point(x: float | None, y: float | None, message: str) -> tuple[float, float]:
    if x is None or y is None:
        raise ValueError(message)
    if not (math.isfinite(x) and math.isfinite(y)) or x < 0 or y < 0:
        raise ValueError("coordinates are CSS pixels of the viewport, so 0 or more")
    return x, y


async def run_steps(
    page: Page,
    steps: Sequence[Step],
    issued_refs: Mapping[str, ElementRef],
    action_timeout_ms: int,
    approved: Sequence[ActionIdentity] | None,
    live: Sequence[Callable[[], bool] | None] | None,
    commits: Sequence[bool] | None,
    allow_confirm: Callable[[bool], None],
    cursor: PageCursor | None = None,
) -> ActResult:
    """Run steps in order, settling after each; stop at the first failure.

    ``commits`` marks the steps the gate passed as a commit (pay, send,
    delete, settings): only while such a step runs and settles may a
    ``confirm()`` it raises be accepted, through ``allow_confirm``.
    """
    validate_steps(steps)
    if approved is not None and len(approved) != len(steps):
        raise ValueError("Each step must have a resolved target.")
    if commits is not None and len(commits) != len(steps):
        raise ValueError("Each step must say whether it commits.")
    results: list[StepResult] = []
    for index, step in enumerate(steps):
        identity = approved[index] if approved is not None else None
        is_live = live[index] if live is not None else None
        allow_confirm(commits is not None and commits[index])
        try:
            result = await _run_step(
                page, index, step, issued_refs, action_timeout_ms, identity, is_live, cursor
            )
        finally:
            allow_confirm(False)
        results.append(result)
        if not result.ok:
            break
    return ActResult(
        results=tuple(results),
        settled=bool(results) and results[-1].settled,
    )


async def _run_step(
    page: Page,
    index: int,
    step: Step,
    issued_refs: Mapping[str, ElementRef],
    action_timeout_ms: int,
    approved: ActionIdentity | None,
    live: Callable[[], bool] | None,
    cursor: PageCursor | None = None,
) -> StepResult:
    started = time.monotonic()
    try:
        locator = await _checked_locator(page, step, issued_refs, action_timeout_ms, approved)
        # ``live`` re-reads the gate's database; keep that read off
        # the event loop so a locked database cannot hold it.
        if live is not None and not await asyncio.to_thread(live):
            raise BrowserDriverError("This run has ended. The action was not taken.")
        if cursor is not None:
            await _point_cursor(page, step, locator, cursor)
        if step.action == "wait_for":
            await _execute(page, step, locator, action_timeout_ms, cursor)
        else:
            with input_scope():
                await _execute(page, step, locator, action_timeout_ms, cursor)
    except BrowserDriverError as error:
        return _failed(index, step, started, error)
    except PlaywrightError as error:
        return _failed(index, step, started, _not_actionable(step, error))
    settle_started = time.monotonic()
    settled = await wait_dom_quiet(page, SETTLE_QUIET_MS, SETTLE_MAX_MS, action_timeout_ms)
    return StepResult(
        index=index,
        action=step.action,
        ok=True,
        settled=settled,
        settle_ms=round((time.monotonic() - settle_started) * 1000),
        elapsed_ms=round((time.monotonic() - started) * 1000),
        error_code=None,
        error=None,
    )


def _failed(index: int, step: Step, started: float, error: BrowserDriverError) -> StepResult:
    return StepResult(
        index=index,
        action=step.action,
        ok=False,
        settled=False,
        settle_ms=0,
        elapsed_ms=round((time.monotonic() - started) * 1000),
        error_code=error.code,
        error=str(error),
    )


def _not_actionable(step: Step, error: PlaywrightError) -> TargetNotActionableError:
    target = f"ref {step.ref}" if step.ref is not None else step.action
    return TargetNotActionableError(f"{step.action} on {target} was not actionable: {error}")


async def _checked_locator(
    page: Page,
    step: Step,
    issued_refs: Mapping[str, ElementRef],
    timeout_ms: int,
    approved: ActionIdentity | None,
) -> Locator | None:
    if approved is not None and page.url != approved.surface:
        raise ApprovalTargetChangedError(TARGET_CHANGED)
    locator: Locator | None = None
    element: ElementRef | None = None
    try:
        if step.action in ("click_at", "drag_at"):
            if approved is not None:
                # Re-resolve the pixel at execution time: what the gate
                # approved is the element that was under it, not the
                # coordinates alone.
                element, fields = await point_identity(page, step, timeout_ms)
                current = ActionIdentity(page.url, element.role, element.name, fields)
                if not matches_identity(approved, current):
                    raise ApprovalTargetChangedError(TARGET_CHANGED)
            return None
        if step.ref is not None:
            locator = await resolve_ref(page, step.ref, issued_refs, timeout_ms)
            element = issued_refs[step.ref]  # resolve_ref matched fresh role and name
        elif approved is not None and step.action == "press":
            locator, element = await focused(page, timeout_ms)
        if approved is not None:
            fields = await form_fields(locator, step, timeout_ms)
            current = ActionIdentity(
                page.url,
                element.role if element else None,
                element.name if element else None,
                fields,
            )
            if not matches_identity(approved, current):
                raise ApprovalTargetChangedError(TARGET_CHANGED)
    except StaleRefError as error:
        if approved is not None:
            raise ApprovalTargetChangedError(TARGET_CHANGED) from error
        raise
    return locator if step.ref is not None else None


async def _execute(
    page: Page,
    step: Step,
    locator: Locator | None,
    timeout_ms: int,
    cursor: PageCursor | None = None,
) -> None:
    match step.action:
        case "click":
            assert locator is not None
            await locator.click(timeout=timeout_ms)
            await _ripple(page, cursor)
        case "type":
            assert locator is not None
            await _type_text(page, locator, _require(step.text, "type needs text"), timeout_ms)
        case "press":
            key = _require(step.key, "press needs a key")
            if key_produces_text(key):
                await refuse_secret_press(page, locator, timeout_ms)
            if locator is None:
                await page.keyboard.press(key)
            else:
                await locator.press(key, timeout=timeout_ms)
        case "select":
            assert locator is not None
            await locator.select_option(
                _require(step.option, "select needs an option"), timeout=timeout_ms
            )
        case "scroll":
            if locator is None:
                await page.mouse.wheel(step.scroll_x, step.scroll_y)
            else:
                await locator.scroll_into_view_if_needed(timeout=timeout_ms)
        case "wait_for":
            text = _require(step.text, "wait_for needs text")
            await page.get_by_text(text).first.wait_for(state="visible", timeout=timeout_ms)
        case "click_at":
            x, y = _require_point(step.x, step.y, "click_at needs x and y")
            await _require_in_viewport(page, step, [(x, y)], timeout_ms)
            await page.mouse.move(x, y)
            await page.mouse.down()
            await page.mouse.up()
            await _ripple(page, cursor)
        case "drag_at":
            x, y = _require_point(step.x, step.y, "drag_at needs x and y")
            to_x, to_y = _require_point(step.to_x, step.to_y, "drag_at needs to_x and to_y")
            await _require_in_viewport(page, step, [(x, y), (to_x, to_y)], timeout_ms)
            await page.mouse.move(x, y)
            await page.mouse.down()
            await _ripple(page, cursor)
            try:
                await page.mouse.move(to_x, to_y, steps=DRAG_MOVES)
            finally:
                await page.mouse.up()


class _CursorSink(Protocol):
    """What ``run_steps`` needs of Max's pointer (see ``cursor.py``)."""

    async def move(self, page: Page, x: float, y: float, label: str) -> None: ...

    async def ripple(self, page: Page) -> None: ...


async def _point_cursor(
    page: Page, step: Step, locator: Locator | None, cursor: _CursorSink
) -> None:
    """Move Max's pointer to the point of ``step`` before it acts there.

    A ref step's point is the element's own box; a pixel step's is the
    point it names. A box that cannot be read is no point: the action runs
    and fails on its own terms, as it did before there was a pointer.
    """
    point: tuple[float, float] | None = None
    if step.action in ("click_at", "drag_at"):
        point = _require_point(step.x, step.y, f"{step.action} needs x and y")
    elif step.action in CURSOR_ACTIONS and locator is not None:
        try:
            # Decoration only: a short bound, and never timeout=0, which
            # disables Playwright's limit and lets a hung page hold the
            # session lock before the step even runs (task 745).
            box = await locator.bounding_box(timeout=250)
        except (PlaywrightError, TimeoutError):
            box = None
        if box is not None:
            point = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    if point is not None:
        await cursor.move(page, point[0], point[1], CURSOR_LABELS[step.action])


async def _ripple(page: Page, cursor: PageCursor | None) -> None:
    if cursor is not None:
        await cursor.ripple(page)


async def _require_in_viewport(
    page: Page, step: Step, points: list[tuple[float, float]], timeout_ms: int
) -> None:
    # Page.evaluate takes no timeout; a hung page would hold the session
    # lock here instead of failing the step (task 745).
    try:
        async with asyncio.timeout(timeout_ms / 1000):
            width, height = await page.evaluate("() => [window.innerWidth, window.innerHeight]")
    except TimeoutError as error:
        raise TargetNotActionableError(
            f"{step.action} could not read the viewport: the page did not answer"
        ) from error
    for x, y in points:
        if x >= width or y >= height:
            raise TargetNotActionableError(
                f"{step.action} point ({x:g}, {y:g}) is outside the "
                f"{width:g}x{height:g} viewport; look again"
            )


async def resolve_ref(
    page: Page,
    ref: str,
    issued_refs: Mapping[str, ElementRef],
    action_timeout_ms: int,
) -> Locator:
    """Resolve a ref from its issuing snapshot, re-validating role and name.

    A fresh snapshot replaces Playwright's ref table; an element whose role
    and name did not change keeps its ref, so the batch's other refs still
    resolve. A missing or renamed element is a stale ref, never a guess.
    """
    if _REF_FORMAT.fullmatch(ref) is None:
        raise StaleRefError(
            f"the ref {ref!r} has the wrong format; use a ref from the latest snapshot"
        )
    issued = issued_refs.get(ref)
    if issued is None:
        raise StaleRefError(f"ref {ref} is not in the latest snapshot; take a new snapshot")
    raw = await page.aria_snapshot(mode="ai", timeout=action_timeout_ms)
    current = parse_snapshot_refs(raw).get(ref)
    if current != issued:
        raise StaleRefError(
            f"ref {ref} was {issued.role} {issued.name!r} in the snapshot and changed; "
            "take a new snapshot"
        )
    locator = page.locator(f"aria-ref={ref}")
    if await locator.count() == 0:
        raise StaleRefError(f"ref {ref} is gone from the page; take a new snapshot")
    return locator


async def _type_text(page: Page, locator: Locator, text: str, action_timeout_ms: int) -> None:
    await refuse_secret_field(locator, action_timeout_ms)
    await locator.focus(timeout=action_timeout_ms)
    if len(text) <= INSERT_OVER_CHARS:
        await locator.press_sequentially(text, timeout=action_timeout_ms)
        return
    await page.keyboard.insert_text(text)


__all__ = [
    "CURSOR_ACTIONS",
    "CURSOR_LABELS",
    "DRAG_MOVES",
    "INSERT_OVER_CHARS",
    "MAX_STEPS",
    "parse_snapshot_refs",
    "run_steps",
    "validate_steps",
]
