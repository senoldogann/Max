"""Multi-step act: resolve refs, re-validate them, act, settle each step."""

import json
import re
import time
from collections.abc import Mapping, Sequence

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from maxd.browser.driver.settle import SETTLE_MAX_MS, SETTLE_QUIET_MS, wait_dom_quiet
from maxd.browser.driver.types import (
    ActResult,
    BrowserDriverError,
    ElementRef,
    StaleRefError,
    Step,
    StepResult,
    TargetNotActionableError,
)

MAX_STEPS = 10
# Text longer than this goes in as one clipboard paste, not key by key.
PASTE_OVER_CHARS = 40

# Refs come from model output: never splice free text into a selector.
_REF_FORMAT: re.Pattern[str] = re.compile(r"^(f\d+)?e\d+$")
# One snapshot element line: role, optional quoted accessible name, ref.
_REF_LINE: re.Pattern[str] = re.compile(
    r'^\s*-\s+(?P<role>[A-Za-z]+)(?:\s+"(?P<name>(?:[^"\\]|\\.)*)")?[^\n]*?'
    r"\[ref=(?P<ref>(?:f\d+)?e\d+)\]"
)

_CLIPBOARD_WRITE = "async (text) => { await navigator.clipboard.writeText(text); }"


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


def _require(value: str | None, message: str) -> str:
    if value is None:
        raise ValueError(message)
    return value


async def run_steps(
    page: Page,
    steps: Sequence[Step],
    issued_refs: Mapping[str, ElementRef],
    action_timeout_ms: int,
) -> ActResult:
    """Run steps in order, settling after each; stop at the first failure."""
    validate_steps(steps)
    results: list[StepResult] = []
    for index, step in enumerate(steps):
        result = await _run_step(page, index, step, issued_refs, action_timeout_ms)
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
) -> StepResult:
    started = time.monotonic()
    try:
        await _execute(page, step, issued_refs, action_timeout_ms)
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


async def _execute(
    page: Page,
    step: Step,
    issued_refs: Mapping[str, ElementRef],
    action_timeout_ms: int,
) -> None:
    match step.action:
        case "click":
            locator = await _resolve(
                page, _require(step.ref, "click needs a ref"), issued_refs, action_timeout_ms
            )
            await locator.click(timeout=action_timeout_ms)
        case "type":
            locator = await _resolve(
                page, _require(step.ref, "type needs a ref"), issued_refs, action_timeout_ms
            )
            await _type_text(
                page, locator, _require(step.text, "type needs text"), action_timeout_ms
            )
        case "press":
            key = _require(step.key, "press needs a key")
            if step.ref is None:
                await page.keyboard.press(key)
            else:
                locator = await _resolve(page, step.ref, issued_refs, action_timeout_ms)
                await locator.press(key, timeout=action_timeout_ms)
        case "select":
            locator = await _resolve(
                page, _require(step.ref, "select needs a ref"), issued_refs, action_timeout_ms
            )
            # Playwright matches the option by value or by label.
            await locator.select_option(
                _require(step.option, "select needs an option"), timeout=action_timeout_ms
            )
        case "scroll":
            if step.ref is None:
                await page.mouse.wheel(step.scroll_x, step.scroll_y)
            else:
                locator = await _resolve(page, step.ref, issued_refs, action_timeout_ms)
                await locator.scroll_into_view_if_needed(timeout=action_timeout_ms)
        case "wait_for":
            text = _require(step.text, "wait_for needs text")
            await page.get_by_text(text).first.wait_for(state="visible", timeout=action_timeout_ms)


async def _resolve(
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
    raw = await page.aria_snapshot(mode="ai", boxes=True, timeout=action_timeout_ms)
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
    await locator.focus(timeout=action_timeout_ms)
    if len(text) <= PASTE_OVER_CHARS:
        await locator.press_sequentially(text, timeout=action_timeout_ms)
        return
    try:
        await page.evaluate(_CLIPBOARD_WRITE, text)
    except PlaywrightError:
        # A non-secure origin has no clipboard API; insert the text as one
        # input event instead of typing it key by key.
        await page.keyboard.insert_text(text)
        return
    await page.keyboard.press("ControlOrMeta+V")


__all__ = ["MAX_STEPS", "PASTE_OVER_CHARS", "parse_snapshot_refs", "run_steps", "validate_steps"]
