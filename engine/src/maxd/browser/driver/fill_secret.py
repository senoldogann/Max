"""Fill one saved password into its field, atomically (task 310).

The model passes only an entry ref and a target element ref; the
secret itself never reaches the model. The fill first checks the
top-level origin in Python, from ``page.main_frame.url`` — the
browser's own URL, which page script cannot forge — requiring https,
the entry host and the default https port. It then checks the
resolved element's own frame in Python (``owner_frame``): the
element must live in the main frame, or in a frame whose URL passes
the same origin check. Only then does the fill run in an isolated
world (CDP ``Page.createIsolatedWorld``), where the page's
replacements of ``window.URL`` and friends do not apply, and the
isolated script requires ``window.top.location.href`` to equal the
exact href Python checked, with a plain ``===``. The same evaluate
asserts that the frame is not a blank or embedded frame, that its
origin is not opaque, that the field is a password field and visible
— and only then sets the value with the native setter, dispatches
``input`` and ``change``, and checks the final length.

The fill fails closed: when the isolated world cannot be set up, or
the frame cannot be found, the fill is ``fill_failed`` — there is no
main-world fallback, so the secret never travels through a
Playwright evaluate argument a page setter could intercept. The
marker that finds the element is random per fill and removed
afterwards; the isolated world fills only when exactly one element
carries it and that element matches the resolved one. Errors are
fixed codes, never Playwright text, and the result carries the
filled length only — never the value.
"""

import logging
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TypedDict, cast
from urllib.parse import urlsplit

from playwright.async_api import CDPSession, Locator, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.act import resolve_ref
from maxd.browser.driver.isolated import (
    IsolatedWorldError,
    call_in_isolated_world,
    create_isolated_world,
)
from maxd.browser.driver.types import ElementRef
from maxd.json_types import JsonObject, JsonValue

_LOG = logging.getLogger(__name__)

#: Fixed codes the evaluate can return; the tool maps each to one
#: model-readable sentence.
FILL_SECRET_CODES: frozenset[str] = frozenset(
    {
        "bad_frame",
        "opaque_origin",
        "cross_origin_frame",
        "not_https",
        "host_mismatch",
        "bad_port",
        "owner_control",
        "run_ended",
        "wrong_field",
        "not_visible",
        "fill_mismatch",
        "fill_failed",
    }
)

#: The marker attribute the isolated world uses to find the element:
#: the value is random per fill, and the marker is removed afterwards.
_MARKER_ATTRIBUTE = "data-max-fill"

# Mark the resolved element and read the facts that identify it, in
# one main-world evaluate: the marker and the facts are taken
# together, so a page script cannot slip a decoy between them. A
# throwing ``setAttribute`` fails the fill closed (see
# :func:`fill_secret_field`); the facts are plain strings and
# numbers, never the secret.
_MARK_SCRIPT = """(el, marker) => {
    el.setAttribute('data-max-fill', marker);
    const rect = el.getBoundingClientRect();
    return {
        tag: (el.tagName || '').toLowerCase(),
        type: (el.getAttribute('type') || '').toLowerCase(),
        autocomplete: (el.getAttribute('autocomplete') || '').toLowerCase(),
        x: Math.round(rect.x), y: Math.round(rect.y),
        width: Math.round(rect.width), height: Math.round(rect.height),
    };
}"""

# The fill, run in an isolated world: it finds the element by the
# marker the main world set (never by a selector the page could
# steer), then runs the same checks. ``secret``, ``topHref``,
# ``marker`` and ``facts`` arrive as call arguments, never in the
# source. Exactly one element may carry the marker, and it must
# match the facts read when the marker was set: a page script that
# copies the marker onto a decoy field fails the fill instead of
# steering it. The field must be an ``input type=password``; a
# ``current-password`` autocomplete on a text input or a textarea is
# refused as the wrong field.
_ISOLATED_FILL_SCRIPT = """function (secret, topHref, marker, facts) {
    const fail = code => ({ok: false, code});
    const marked = [];
    for (const candidate of document.querySelectorAll('[data-max-fill]')) {
        if (candidate.getAttribute('data-max-fill') === marker) marked.push(candidate);
    }
    if (marked.length !== 1) return fail('fill_failed');
    const element = marked[0];
    const rect = element.getBoundingClientRect();
    if ((element.tagName || '').toLowerCase() !== facts.tag
        || (element.getAttribute('type') || '').toLowerCase() !== facts.type
        || (element.getAttribute('autocomplete') || '').toLowerCase() !== facts.autocomplete
        || Math.round(rect.x) !== facts.x || Math.round(rect.y) !== facts.y
        || Math.round(rect.width) !== facts.width
        || Math.round(rect.height) !== facts.height) return fail('fill_failed');
    const href = window.location.href;
    if (href.startsWith('about:') || href.startsWith('data:') || href.startsWith('blob:')) {
        return fail('bad_frame');
    }
    if (window.origin === 'null') return fail('opaque_origin');
    let actualTopHref;
    try { actualTopHref = window.top.location.href; }
    catch (e) { return fail('cross_origin_frame'); }
    if (actualTopHref !== topHref) return fail('host_mismatch');
    const tag = (element.tagName || '').toLowerCase();
    const type = (element.getAttribute('type') || '').toLowerCase();
    if (tag !== 'input' || type !== 'password') return fail('wrong_field');
    const visible = (() => {
        if (element.disabled) return false;
        let node = element;
        while (node && node !== document.documentElement) {
            const style = getComputedStyle(node);
            if (style.display === 'none' || style.visibility === 'hidden'
                || parseFloat(style.opacity || '1') === 0) return false;
            node = node.parentElement;
        }
        if (element.offsetParent === null
            && getComputedStyle(element).position !== 'fixed') return false;
        const rects = element.getClientRects();
        if (rects.length === 0) return false;
        const rect = rects[0];
        if (rect.width <= 0 || rect.height <= 0) return false;
        return rect.bottom > 0 && rect.right > 0
            && rect.top < window.innerHeight && rect.left < window.innerWidth;
    })();
    if (!visible) return fail('not_visible');
    const setter = Object.getOwnPropertyDescriptor(
        window.HTMLInputElement.prototype, 'value').set;
    setter.call(element, secret);
    element.dispatchEvent(new Event('input', {bubbles: true}));
    element.dispatchEvent(new Event('change', {bubbles: true}));
    if (element.value.length !== secret.length) return fail('fill_mismatch');
    element.removeAttribute('data-max-fill');
    return {ok: true, length: secret.length};
}"""


class _ElementFacts(TypedDict):
    tag: str
    type: str
    autocomplete: str
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class FillSecretResult:
    """The outcome of one fill: success with the filled length, or a fixed code."""

    ok: bool
    code: str | None
    length: int | None


def _origin_refusal(url: str, host: str) -> str | None:
    """The refusal code for a top-level URL that is not the entry's origin, or ``None``.

    The origin is scheme, host and port: a page on another port is
    another origin, even on the same host. Checked in Python from the
    browser's URL, never from a value page script could forge.
    """
    try:
        parsed = urlsplit(url)
    except ValueError:
        return "bad_frame"
    if parsed.scheme in ("about", "data", "blob", ""):
        return "bad_frame"
    if parsed.scheme != "https":
        return "not_https"
    if parsed.hostname != host:
        return "host_mismatch"
    try:
        port = parsed.port
    except ValueError:
        return "bad_port"
    if port is not None and port != 443:
        return "bad_port"
    return None


def _result_from(raw: object) -> FillSecretResult:
    """The evaluate result as a fill outcome; anything else is ``fill_failed``."""
    if not isinstance(raw, dict):
        return FillSecretResult(False, "fill_failed", None)
    outcome = cast(dict[str, object], raw)
    if outcome.get("ok") is True:
        length = outcome.get("length")
        if isinstance(length, int) and not isinstance(length, bool):
            return FillSecretResult(True, None, length)
        return FillSecretResult(False, "fill_failed", None)
    code = outcome.get("code")
    if isinstance(code, str) and code in FILL_SECRET_CODES:
        return FillSecretResult(False, code, None)
    return FillSecretResult(False, "fill_failed", None)


def _checked_facts(raw: object) -> _ElementFacts | None:
    """The mark evaluate's result as element facts, or ``None`` when its shape is wrong."""
    if not isinstance(raw, dict):
        return None
    fields = cast(dict[str, object], raw)
    tag, type_, autocomplete = fields.get("tag"), fields.get("type"), fields.get("autocomplete")
    if not isinstance(tag, str) or not isinstance(type_, str) or not isinstance(autocomplete, str):
        return None
    box: list[int] = []
    for key in ("x", "y", "width", "height"):
        value = fields.get(key)
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        box.append(int(value))
    return {
        "tag": tag,
        "type": type_,
        "autocomplete": autocomplete,
        "x": box[0],
        "y": box[1],
        "width": box[2],
        "height": box[3],
    }


async def _mark_element(locator: Locator, marker: str, timeout_ms: int) -> _ElementFacts:
    """Mark the resolved element and read its identity facts, in one evaluate.

    Raises :class:`IsolatedWorldError` when the marker cannot be
    set or the facts are malformed; the caller fails closed.
    """
    try:
        raw = await locator.evaluate(_MARK_SCRIPT, marker, timeout=timeout_ms)
    except PlaywrightError as error:
        raise IsolatedWorldError from error
    facts = _checked_facts(raw)
    if facts is None:
        raise IsolatedWorldError
    return facts


async def _element_frame_url(locator: Locator, timeout_ms: int) -> str:
    """The resolved element's frame URL, from the element itself.

    Raises :class:`IsolatedWorldError` when it cannot be read.
    """
    try:
        frame_url = await locator.evaluate(
            "(el) => el.ownerDocument.defaultView.location.href",
            timeout=timeout_ms,
        )
    except PlaywrightError as error:
        raise IsolatedWorldError from error
    if not isinstance(frame_url, str):
        raise IsolatedWorldError
    return frame_url


async def _unmark(locator: Locator, timeout_ms: int) -> None:
    """Remove the marker, whatever the fill did; a failure is logged, not silent."""
    try:
        await locator.evaluate(
            "(el) => el.removeAttribute('data-max-fill')",
            timeout=timeout_ms,
        )
    except PlaywrightError as error:
        _LOG.warning(
            "fill_secret_marker_cleanup_failed",
            extra={"error": type(error).__name__},
        )


async def _fill_isolated(
    page: Page,
    locator: Locator,
    secret: str,
    top_href: str,
    timeout_ms: int,
) -> FillSecretResult:
    """Fill in an isolated world of the element's own frame.

    Raises :class:`IsolatedWorldError` when the world could not be
    set up; the caller fails closed, never in another world. A
    script outcome (including a refusal) is returned as is.
    """
    marker = secrets.token_hex(8)
    facts = await _mark_element(locator, marker, timeout_ms)
    try:
        frame_url = await _element_frame_url(locator, timeout_ms)
        cdp: CDPSession = await page.context.new_cdp_session(page)
        try:
            context_id = await create_isolated_world(cdp, frame_url)
            arguments: list[JsonObject] = [
                {"value": secret},
                {"value": top_href},
                {"value": marker},
                {"value": cast(JsonValue, dict(facts))},
            ]
            raw = await call_in_isolated_world(
                cdp,
                context_id,
                _ISOLATED_FILL_SCRIPT,
                arguments,
            )
            return _result_from(raw)
        finally:
            await cdp.detach()
    finally:
        await _unmark(locator, timeout_ms)


async def _element_frame_refusal(page: Page, locator: Locator, host: str) -> str | None:
    """The refusal when the resolved element's frame is not the entry's origin.

    The frame comes from Playwright in Python, before the secret
    leaves Python: the element must live in the main frame, or in a
    frame whose own URL passes the origin check. A frame that cannot
    be read fails closed.
    """
    try:
        handle = await locator.element_handle()
    except PlaywrightError:
        return "fill_failed"
    try:
        frame = await handle.owner_frame()
    except PlaywrightError:
        return "fill_failed"
    if frame is None:
        return "fill_failed"
    if frame is page.main_frame:
        return None
    if _origin_refusal(frame.url, host) is not None:
        return "cross_origin_frame"
    return None


async def fill_secret_field(
    page: Page,
    ref: str,
    issued_refs: Mapping[str, ElementRef],
    timeout_ms: int,
    host: str,
    secret: str,
) -> FillSecretResult:
    """Resolve ``ref`` against its issuing snapshot, then fill it in one evaluate.

    A stale ref raises ``StaleRefError`` like any other act step; a
    Playwright failure around the evaluate is ``fill_failed``. The
    fill fails closed: any isolated-world setup failure is
    ``fill_failed``, never a main-world retry.
    """
    refusal = _origin_refusal(page.main_frame.url, host)
    if refusal is not None:
        return FillSecretResult(False, refusal, None)
    top_href = page.main_frame.url
    locator: Locator = await resolve_ref(page, ref, issued_refs, timeout_ms)
    frame_refusal = await _element_frame_refusal(page, locator, host)
    if frame_refusal is not None:
        return FillSecretResult(False, frame_refusal, None)
    try:
        return await _fill_isolated(page, locator, secret, top_href, timeout_ms)
    except (IsolatedWorldError, PlaywrightError) as error:
        _LOG.warning(
            "fill_secret_isolated_failed",
            extra={"error": type(error).__name__},
        )
        return FillSecretResult(False, "fill_failed", None)


__all__ = ["FILL_SECRET_CODES", "FillSecretResult", "fill_secret_field"]
