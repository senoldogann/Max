"""Read only live accessibility identity and form labels, never field values."""

import json
import re
from typing import cast

from playwright.async_api import Locator, Page

from maxd.action_identity import ActionIdentity
from maxd.browser.driver.types import ElementRef, Step

_REF = re.compile(r"^(f\d+)?e\d+$")
_ROLE_LINE = re.compile(r'^\s*-\s+([A-Za-z]+)(?:\s+"((?:[^"\\]|\\.)*)")?')
_FORM_ACTIONS = frozenset({"click", "type", "press", "select"})
_FIELDS = """element => {
    const form = element.form || element.closest('form');
    const controls = form ? Array.from(form.elements) : [element];
    const attributes = ['name', 'autocomplete', 'aria-label', 'placeholder'];
    return [...new Set(controls.flatMap(control =>
        attributes.map(name => (control.getAttribute(name) || '').slice(0, 100))
    ).filter(Boolean))].sort();
}"""


def _root_identity(snapshot: str) -> ElementRef:
    match = _ROLE_LINE.match(snapshot)
    if match is None:
        return ElementRef("", "")
    name = match.group(2)
    if name is None:
        return ElementRef(match.group(1), "")
    try:
        return ElementRef(match.group(1), str(json.loads(f'"{name}"')))
    except ValueError:
        return ElementRef(match.group(1), name)


async def focused(page: Page, timeout_ms: int) -> tuple[Locator | None, ElementRef | None]:
    target = page.locator(":focus").first
    if not await target.count():
        return None, None
    return target, _root_identity(await target.aria_snapshot(timeout=timeout_ms))


async def form_fields(locator: Locator | None, step: Step, timeout_ms: int) -> tuple[str, ...]:
    if locator is None or step.action not in _FORM_ACTIONS:
        return ()
    result = cast(list[str], await locator.evaluate(_FIELDS, timeout=timeout_ms))
    return tuple(result)


async def plan_identity(
    page: Page, step: Step, issued: ElementRef | None, timeout_ms: int
) -> ActionIdentity:
    locator: Locator | None = None
    element = issued
    if step.ref is not None and _REF.fullmatch(step.ref):
        locator = page.locator(f"aria-ref={step.ref}")
    elif step.action == "press":
        locator, element = await focused(page, timeout_ms)
    fields = await form_fields(locator, step, timeout_ms)
    return ActionIdentity(
        page.url, element.role if element else None, element.name if element else None, fields
    )
