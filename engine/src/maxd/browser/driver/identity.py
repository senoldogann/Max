"""Read only live accessibility identity and form labels, never field values."""

import asyncio
import json
import re
from typing import TypedDict, cast

from playwright.async_api import ElementHandle, Frame, JSHandle, Locator, Page

from maxd.action_identity import ActionIdentity
from maxd.browser.driver.types import ElementRef, Step

_REF = re.compile(r"^(f\d+)?e\d+$")
_ROLE_LINE = re.compile(r'^\s*-\s+([A-Za-z]+)(?:\s+"((?:[^"\\]|\\.)*)")?')
_FORM_ACTIONS = frozenset({"click", "type", "press", "select", "click_at", "drag_at"})
_FIELDS = """element => {
    const form = element.form || element.closest('form');
    const controls = form ? Array.from(form.elements) : [element];
    const attributes = ['name', 'autocomplete', 'aria-label', 'placeholder'];
    const descriptors = controls.flatMap(control => {
        const labels = attributes.map(name => (control.getAttribute(name) || '').slice(0, 100));
        if (control.type === 'password' || control.type === 'file') {
            labels.push('protected-type=' + control.type);
        }
        return labels;
    });
    return [...new Set(descriptors.filter(Boolean))].sort();
}"""

# The element under a viewport pixel, piercing open shadow roots. The
# candidate is the nearest actionable ancestor, so a pixel on the span or
# icon inside a "Send" button gates as that button, not as the span.
_AT_POINT = """([x, y]) => {
    let element = document.elementFromPoint(x, y);
    while (element && element.shadowRoot) {
        const inner = element.shadowRoot.elementFromPoint(x, y);
        if (!inner || inner === element) break;
        element = inner;
    }
    return element;
}"""
_CANDIDATE = """element => element.closest(
    'button, a[href], input, select, textarea, label, summary, ' +
    '[role], [tabindex], [contenteditable]'
) || element"""
# Role and accessible name, mirroring what the aria snapshot would call the
# candidate, without reading any field value. Text is only a name when it is
# short, or the candidate is itself actionable: a pixel on empty page area
# must not inherit the whole page's words.
_DESCRIBE = """element => {
    const clean = text => (text || '').replace(/\\s+/g, ' ').trim().slice(0, 200);
    const tag = element.tagName.toLowerCase();
    const type = (element.getAttribute('type') || '').toLowerCase();
    const implicit = {
        button: 'button', select: 'combobox', textarea: 'textbox', img: 'img',
        canvas: 'img', iframe: 'iframe', frame: 'iframe', p: 'paragraph',
        li: 'listitem', ul: 'list', ol: 'list', table: 'table', nav: 'navigation',
        main: 'main', form: 'form', summary: 'button',
    }[tag] || (/^h[1-6]$/.test(tag) ? 'heading'
        : tag === 'a' && element.hasAttribute('href') ? 'link'
        : tag === 'input' ? ({
            checkbox: 'checkbox', radio: 'radio', range: 'slider',
            submit: 'button', button: 'button', reset: 'button', image: 'button',
            search: 'searchbox', number: 'spinbutton', hidden: 'generic',
        }[type] || 'textbox')
        : 'generic');
    const role = (element.getAttribute('role') || '').trim().split(/\\s+/)[0] || implicit;
    const labelledBy = (element.getAttribute('aria-labelledby') || '')
        .split(/\\s+/).filter(Boolean)
        .map(id => document.getElementById(id))
        .filter(Boolean)
        .map(node => clean(node.innerText || node.textContent))
        .filter(Boolean).join(' ');
    const label = element.labels && element.labels.length
        ? clean(element.labels[0].innerText || element.labels[0].textContent) : '';
    const actionable = element.matches(
        'button, a[href], input, select, textarea, summary, [role], [tabindex]'
    );
    const text = clean(element.innerText || element.textContent);
    const name = labelledBy
        || clean(element.getAttribute('aria-label'))
        || label
        || clean(element.getAttribute('alt'))
        || (['submit', 'button', 'reset'].includes(type)
            ? clean(element.getAttribute('value')) : '')
        || clean(element.getAttribute('placeholder'))
        || clean(element.getAttribute('title'))
        || (actionable || text.length <= 80 ? text : '');
    const rect = element.getBoundingClientRect();
    return {
        tag, role, name,
        left: rect.left, top: rect.top, width: rect.width, height: rect.height,
        clientLeft: element.clientLeft || 0, clientTop: element.clientTop || 0,
        offsetWidth: element.offsetWidth || rect.width,
        offsetHeight: element.offsetHeight || rect.height,
    };
}"""
_MAX_FRAME_DEPTH = 10


class _Described(TypedDict):
    tag: str
    role: str
    name: str
    left: float
    top: float
    width: float
    height: float
    clientLeft: float
    clientTop: float
    offsetWidth: float
    offsetHeight: float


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


async def form_fields(
    locator: Locator | ElementHandle | None, step: Step, timeout_ms: int
) -> tuple[str, ...]:
    if locator is None or step.action not in _FORM_ACTIONS:
        return ()
    if isinstance(locator, Locator):
        result = cast(list[str], await locator.evaluate(_FIELDS, timeout=timeout_ms))
    else:
        result = cast(
            list[str],
            await asyncio.wait_for(locator.evaluate(_FIELDS), timeout_ms / 1000),
        )
    return tuple(result)


async def _point_in_frame(
    frame: Frame, x: float, y: float, timeout_ms: int, depth: int
) -> tuple[ElementRef, tuple[str, ...]]:
    """The identity of whatever a main-frame viewport pixel would land on."""
    handle: JSHandle = await asyncio.wait_for(
        frame.evaluate_handle(_AT_POINT, [x, y]), timeout_ms / 1000
    )
    element: ElementHandle | None = handle.as_element()
    if element is None:
        await handle.dispose()
        return ElementRef("", ""), ()
    try:
        described = cast(
            _Described,
            await asyncio.wait_for(element.evaluate(_DESCRIBE), timeout_ms / 1000),
        )
        if described["tag"] in ("iframe", "frame") and depth < _MAX_FRAME_DEPTH:
            inner: Frame | None = await element.content_frame()
            if inner is not None:
                # Translate into the frame's own viewport, undoing any CSS
                # scaling of the frame element and skipping its border.
                scale_x = described["width"] / described["offsetWidth"] or 1.0
                scale_y = described["height"] / described["offsetHeight"] or 1.0
                return await _point_in_frame(
                    inner,
                    (x - described["left"]) / scale_x - described["clientLeft"],
                    (y - described["top"]) / scale_y - described["clientTop"],
                    timeout_ms,
                    depth + 1,
                )
        if described["tag"] in ("html", "body"):
            return ElementRef("", ""), ()
        candidate_handle: JSHandle = await asyncio.wait_for(
            element.evaluate_handle(_CANDIDATE), timeout_ms / 1000
        )
        candidate: ElementHandle | None = candidate_handle.as_element()
        if candidate is None:
            await candidate_handle.dispose()
            return ElementRef(described["role"], described["name"]), ()
        try:
            target = cast(
                _Described,
                await asyncio.wait_for(candidate.evaluate(_DESCRIBE), timeout_ms / 1000),
            )
            fields = cast(
                list[str],
                await asyncio.wait_for(candidate.evaluate(_FIELDS), timeout_ms / 1000),
            )
            return ElementRef(target["role"], target["name"]), tuple(fields)
        finally:
            await candidate.dispose()
    finally:
        await element.dispose()


async def point_identity(
    page: Page, step: Step, timeout_ms: int
) -> tuple[ElementRef, tuple[str, ...]]:
    """Gate identity for a click_at/drag_at step, from the live page.

    A drag is gated on both ends: the press can commit where it lands, and
    the release can commit where it drops. When the ends differ, the name
    carries both and the role is left blank, so neither end's label can hide
    behind the other end's passive role.
    """
    assert step.x is not None and step.y is not None
    start, start_fields = await _point_in_frame(page.main_frame, step.x, step.y, timeout_ms, 0)
    if step.action != "drag_at":
        return start, start_fields
    assert step.to_x is not None and step.to_y is not None
    end, end_fields = await _point_in_frame(page.main_frame, step.to_x, step.to_y, timeout_ms, 0)
    fields = tuple(sorted({*start_fields, *end_fields}))
    if start == end:
        return start, fields
    names = [name for name in dict.fromkeys((start.name, end.name)) if name]
    role = start.role if start.role == end.role else ""
    return ElementRef(role, " → ".join(names)), fields


async def plan_identity(
    page: Page, step: Step, issued: ElementRef | None, timeout_ms: int
) -> ActionIdentity:
    if step.action in ("click_at", "drag_at"):
        element, fields = await point_identity(page, step, timeout_ms)
        return ActionIdentity(page.url, element.role, element.name, fields)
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
