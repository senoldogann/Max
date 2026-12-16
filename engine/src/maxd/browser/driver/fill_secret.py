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
from typing import cast
from urllib.parse import urlsplit

from playwright.async_api import CDPSession, Frame, Locator, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.act import resolve_ref
from maxd.browser.driver.fill_secret_logic import (
    FILL_SECRET_CODES,
    PROCESSOR_DOMAINS,
    ElementFacts,
    FillCheck,
    FillSecretResult,
    amount_as_shown,
    checked_facts,
    origin_refusal,
    processor_frame_refusal,
    result_from,
)
from maxd.browser.driver.isolated import (
    IsolatedWorldError,
    call_in_isolated_world,
    create_isolated_world,
)
from maxd.browser.driver.types import ElementRef
from maxd.json_types import JsonObject, JsonValue

_LOG = logging.getLogger(__name__)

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
_ISOLATED_FILL_SCRIPT = """function (secret, topHref, marker, facts, tokens, processorDomains) {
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
    catch (e) {
        // A payment-processor frame (task 311) cannot read the top
        // href. Python checked the top URL and every ancestor frame;
        // here this frame's own origin must be on the processor
        // allowlist (the flag alone is not trusted), and the browser's
        // own ancestor origins must all be the merchant origin Python
        // checked, so a foreign frame between here and the top, or a
        // top page that moved to another origin, refuses.
        if (!processorDomains) return fail('cross_origin_frame');
        const own = window.location;
        if (own.protocol !== 'https:' || own.port !== ''
            || !processorDomains.some(
                domain => own.hostname === domain || own.hostname.endsWith('.' + domain)
            )) return fail('cross_origin_frame');
        const ancestors = own.ancestorOrigins;
        if (!ancestors || ancestors.length === 0) return fail('cross_origin_frame');
        const topOrigin = new URL(topHref).origin;
        for (let index = 0; index < ancestors.length; index += 1) {
            if (ancestors[index] === topOrigin) continue;
            return fail(index === ancestors.length - 1 ? 'host_mismatch' : 'cross_origin_frame');
        }
        actualTopHref = topHref;
    }
    if (actualTopHref !== topHref) return fail('host_mismatch');
    const tag = (element.tagName || '').toLowerCase();
    const type = (element.getAttribute('type') || '').toLowerCase();
    if (tokens) {
        // Address/personal_info (task 376): autocomplete must still
        // name the chosen role; plain-text fields only.
        const own = (element.getAttribute('autocomplete') || '').toLowerCase().split(/\\s+/);
        if (!tokens.some(token => own.includes(token))) return fail('wrong_field');
        const textTypes = ['', 'text', 'email', 'tel', 'date', 'search', 'url', 'number'];
        if (tag === 'input' ? !textTypes.includes(type) : tag !== 'textarea') {
            return fail('wrong_field');
        }
    } else if (tag !== 'input' || type !== 'password') return fail('wrong_field');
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
    const proto = tag === 'textarea'
        ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
    setter.call(element, secret);
    element.dispatchEvent(new Event('input', {bubbles: true}));
    element.dispatchEvent(new Event('change', {bubbles: true}));
    if (element.value.length !== secret.length) return fail('fill_mismatch');
    element.removeAttribute('data-max-fill');
    return {ok: true, length: secret.length};
}"""


async def _mark_element(locator: Locator, marker: str, timeout_ms: int) -> ElementFacts:
    """Mark the resolved element and read its identity facts, in one evaluate.

    Raises :class:`IsolatedWorldError` when the marker cannot be
    set or the facts are malformed; the caller fails closed.
    """
    try:
        raw = await locator.evaluate(_MARK_SCRIPT, marker, timeout=timeout_ms)
    except PlaywrightError as error:
        raise IsolatedWorldError from error
    facts = checked_facts(raw)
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
    check: FillCheck,
    field_tokens: frozenset[str] | None = None,
    allow_processor_frame: bool = False,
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
                {"value": cast(JsonValue, sorted(field_tokens) if field_tokens else None)},
                {
                    "value": cast(
                        JsonValue, list(PROCESSOR_DOMAINS) if allow_processor_frame else None
                    )
                },
            ]
            # The last check before the secret leaves Python: no
            # await between it and the send, so nothing — a Stop, a
            # Block, the owner taking control — can land in between.
            refusal = check()
            if refusal is not None:
                return FillSecretResult(False, refusal, None)
            raw = await call_in_isolated_world(
                cdp,
                context_id,
                _ISOLATED_FILL_SCRIPT,
                arguments,
            )
            return result_from(raw)
        finally:
            try:
                await cdp.detach()
            except PlaywrightError as error:
                # A detach failure must not un-fill a fill that
                # worked (or turn a refusal into fill_failed): the
                # result already produced stands, and only the
                # error's type is logged.
                _LOG.warning(
                    "fill_secret_detach_failed",
                    extra={"error": type(error).__name__},
                )
    finally:
        await _unmark(locator, timeout_ms)


def _ancestor_urls(frame: Frame) -> list[str]:
    """The URLs of every frame above ``frame``, parent first, main frame last."""
    urls: list[str] = []
    parent = frame.parent_frame
    while parent is not None:
        urls.append(parent.url)
        parent = parent.parent_frame
    return urls


async def _element_frame_refusal(
    page: Page,
    locator: Locator,
    host: str,
    allow_processor_frame: bool,
    approved_frame_host: str | None,
) -> str | None:
    """The refusal when the resolved element's frame is not the entry's origin.

    The frame comes from Playwright in Python, before the secret
    leaves Python: the element must live in the main frame, or in a
    frame whose own URL passes the origin check. A card field may
    live in the one payment-processor frame the owner approved (task
    311): its host must equal ``approved_frame_host`` and every
    frame above it must be same-origin with ``host``. A frame that
    cannot be read fails closed.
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
    if allow_processor_frame:
        return processor_frame_refusal(
            frame.url,
            frame is page.main_frame,
            _ancestor_urls(frame),
            host,
            approved_frame_host,
        )
    if frame is page.main_frame:
        return None
    if origin_refusal(frame.url, host) is not None:
        return "cross_origin_frame"
    return None


async def fill_secret_field(
    page: Page,
    ref: str,
    issued_refs: Mapping[str, ElementRef],
    timeout_ms: int,
    host: str,
    secret: str,
    expected_url: str,
    check: FillCheck,
    field_tokens: frozenset[str] | None,
    allow_processor_frame: bool,
    approved_frame_host: str | None,
) -> FillSecretResult:
    """Resolve ``ref`` against its issuing snapshot, then fill it in one evaluate.

    ``expected_url`` is the top-level URL the gate judged: a page
    that moved on since is ``changed``, as ``browser_act`` refuses.
    ``check`` runs again immediately before the secret is sent (see
    :data:`FillCheck`). A stale ref raises ``StaleRefError`` like
    any other act step; a Playwright failure around the evaluate is
    ``fill_failed``. The fill fails closed: any isolated-world
    setup failure is ``fill_failed``, never a main-world retry.
    """
    if page.main_frame.url != expected_url:
        return FillSecretResult(False, "changed", None)
    refusal = origin_refusal(page.main_frame.url, host)
    if refusal is not None:
        return FillSecretResult(False, refusal, None)
    top_href = page.main_frame.url
    locator: Locator = await resolve_ref(page, ref, issued_refs, timeout_ms)
    frame_refusal = await _element_frame_refusal(
        page, locator, host, allow_processor_frame, approved_frame_host
    )
    if frame_refusal is not None:
        return FillSecretResult(False, frame_refusal, None)
    try:
        return await _fill_isolated(
            page,
            locator,
            secret,
            top_href,
            timeout_ms,
            check,
            field_tokens,
            allow_processor_frame,
        )
    except (IsolatedWorldError, PlaywrightError) as error:
        _LOG.warning(
            "fill_secret_isolated_failed",
            extra={"error": type(error).__name__},
        )
        return FillSecretResult(False, "fill_failed", None)


async def field_autocomplete(
    page: Page, ref: str, issued_refs: Mapping[str, ElementRef], timeout_ms: int
) -> str | None:
    """The field's autocomplete, read before any secret (376)."""
    try:
        locator = await resolve_ref(page, ref, issued_refs, timeout_ms)
        raw = await locator.evaluate(
            "(el) => (el.getAttribute('autocomplete') || '').toLowerCase()",
            timeout=timeout_ms,
        )
    except PlaywrightError:
        return None
    return raw if isinstance(raw, str) else None


async def card_field_facts(
    page: Page, ref: str, issued_refs: Mapping[str, ElementRef], timeout_ms: int
) -> tuple[str | None, str | None]:
    """A card field's frame host and the amount as shown (task 311).

    Read before any secret and before the gate, so the approval card
    can name the field-frame host when it differs from the merchant
    and the amount exactly as the page shows it. ``""`` as the frame
    host means it could not be read and the caller must refuse; an
    unreadable or ambiguous amount is ``None`` ("not shown"), never
    invented. The frame host comes from Playwright in Python, never
    from page script.
    """
    locator = await resolve_ref(page, ref, issued_refs, timeout_ms)
    try:
        handle = await locator.element_handle()
        frame = await handle.owner_frame()
    except PlaywrightError:
        return "", None
    if frame is None:
        return "", None
    parsed = urlsplit(frame.url)
    frame_host = None if frame is page.main_frame else parsed.hostname
    if frame_host and parsed.port not in (None, 443):
        frame_host = f"{frame_host}:{parsed.port}"
    if frame is not page.main_frame and not frame_host:
        return "", None
    try:
        text = (await page.main_frame.locator("body").inner_text(timeout=timeout_ms))[:20000]
    except PlaywrightError:
        return frame_host, None
    return frame_host, amount_as_shown(text)


__all__ = [
    "FILL_SECRET_CODES",
    "FillCheck",
    "FillSecretResult",
    "card_field_facts",
    "field_autocomplete",
    "fill_secret_field",
    "origin_refusal",
]
