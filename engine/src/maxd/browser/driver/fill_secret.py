"""Fill one saved password into its field, atomically (task 310).

The model passes only an entry ref and a target element ref; the
secret itself never reaches the model. The fill first checks the
top-level origin in Python, from ``page.main_frame.url`` — the
browser's own URL, which page script cannot forge — requiring https,
the entry host and the default https port. It then runs the fill in
an isolated world (CDP ``Page.createIsolatedWorld``), where the page's
replacements of ``window.URL`` and friends do not apply, and the
isolated script requires ``window.top.location.href`` to equal the
exact href Python checked, with a plain ``===``. The same evaluate
asserts that the frame is not a blank or embedded frame, that its
origin is not opaque, that the field is a password field and visible
— and only then sets the value with the native setter, dispatches
``input`` and ``change``, and checks the final length. One evaluate
closes the check-to-type race of key-by-key typing after one focus.

When the isolated world cannot be set up, the fill falls back to one
main-world ``locator.evaluate`` with the same Python check and the
same ``===`` assertion; the fallback is logged. Errors are fixed
codes, never Playwright text: the evaluate returns a small object,
and a Playwright failure around it is ``fill_failed``. The result
carries the filled length only — never the value.
"""

import contextlib
import logging
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import cast
from urllib.parse import urlsplit

from playwright.async_api import CDPSession, Locator, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.act import resolve_ref
from maxd.browser.driver.types import ElementRef
from maxd.json_types import JsonObject

_LOG = logging.getLogger(__name__)

type _Send = Callable[[str, JsonObject], Awaitable[JsonObject]]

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
        "wrong_field",
        "not_visible",
        "fill_mismatch",
        "fill_failed",
    }
)

#: The marker attribute the isolated world uses to find the element:
#: the value is random per fill, and the marker is removed afterwards.
_MARKER_ATTRIBUTE = "data-max-fill"

# The checks the fill runs in the element's own frame. ``args``
# carries the secret and the exact top href Python checked (never
# interpolated into the source, so a failure cannot echo the value).
# The top href is compared with a plain ``===``: no page-replaceable
# call stands between the check and the fill. The field must be an
# ``input type=password``; a ``current-password`` autocomplete on a
# text input or a textarea is refused as the wrong field.
_FILL_SCRIPT = """(element, args) => {
    const fail = code => ({ok: false, code});
    const href = window.location.href;
    if (href.startsWith('about:') || href.startsWith('data:') || href.startsWith('blob:')) {
        return fail('bad_frame');
    }
    if (window.origin === 'null') return fail('opaque_origin');
    let topHref;
    try { topHref = window.top.location.href; } catch (e) { return fail('cross_origin_frame'); }
    if (topHref !== args.topHref) return fail('host_mismatch');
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
    setter.call(element, args.secret);
    element.dispatchEvent(new Event('input', {bubbles: true}));
    element.dispatchEvent(new Event('change', {bubbles: true}));
    if (element.value.length !== args.secret.length) return fail('fill_mismatch');
    return {ok: true, length: args.secret.length};
}"""

# The same fill, run in an isolated world: it finds the element by
# the marker the main world set (never by a selector the page could
# steer), then runs the same checks. ``secret``, ``topHref`` and
# ``marker`` arrive as call arguments, never in the source.
_ISOLATED_FILL_SCRIPT = """function (secret, topHref, marker) {
    const fail = code => ({ok: false, code});
    const element = (() => {
        for (const candidate of document.querySelectorAll('[data-max-fill]')) {
            if (candidate.getAttribute('data-max-fill') === marker) return candidate;
        }
        return null;
    })();
    if (!element) return fail('fill_failed');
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


class _IsolatedWorldError(Exception):
    """The isolated world could not be set up; the caller falls back."""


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


def _frame_id(tree: JsonObject, url: str) -> str | None:
    """The id of the frame at ``url`` in a CDP frame tree, or ``None`` when ambiguous."""
    found: list[str] = []

    def walk(node: JsonObject) -> None:
        frame = node.get("frame")
        if isinstance(frame, dict):
            if frame.get("url") == url and isinstance(frame.get("id"), str):
                found.append(cast(str, frame["id"]))
            children = node.get("childFrames")
            if isinstance(children, list):
                for child in children:
                    if isinstance(child, dict):
                        walk(cast(JsonObject, child))

    walk(tree)
    return found[0] if len(found) == 1 else None


async def _fill_isolated(
    page: Page,
    locator: Locator,
    secret: str,
    top_href: str,
    timeout_ms: int,
) -> FillSecretResult:
    """Fill in an isolated world of the element's own frame.

    Raises :class:`_IsolatedWorldError` when the world could not be
    set up, so the caller can fall back; a script outcome (including
    a refusal) is returned as is, never retried in the main world.
    """
    marker = secrets.token_hex(8)
    try:
        await locator.evaluate(
            "(el, marker) => el.setAttribute('data-max-fill', marker)",
            marker,
            timeout=timeout_ms,
        )
    except PlaywrightError as error:
        raise _IsolatedWorldError from error
    try:
        try:
            frame_url = await locator.evaluate(
                "(el) => el.ownerDocument.defaultView.location.href",
                timeout=timeout_ms,
            )
        except PlaywrightError as error:
            raise _IsolatedWorldError from error
        if not isinstance(frame_url, str):
            raise _IsolatedWorldError
        cdp: CDPSession = await page.context.new_cdp_session(page)
        try:
            send = cast(_Send, cdp.send)
            tree = await send("Page.getFrameTree", {})
            frame_tree = tree.get("frameTree")
            if not isinstance(frame_tree, dict):
                raise _IsolatedWorldError
            frame_id = _frame_id(frame_tree, frame_url)
            if frame_id is None:
                raise _IsolatedWorldError
            world = await send(
                "Page.createIsolatedWorld",
                {"frameId": frame_id, "worldName": "max-fill"},
            )
            context_id = world.get("executionContextId")
            if not isinstance(context_id, int) or isinstance(context_id, bool):
                raise _IsolatedWorldError
            called = await send(
                "Runtime.callFunctionOn",
                {
                    "functionDeclaration": _ISOLATED_FILL_SCRIPT,
                    "arguments": [
                        {"value": secret},
                        {"value": top_href},
                        {"value": marker},
                    ],
                    "executionContextId": context_id,
                    "returnByValue": True,
                },
            )
            if "exceptionDetails" in called:
                return FillSecretResult(False, "fill_failed", None)
            result = called.get("result")
            if not isinstance(result, dict):
                return FillSecretResult(False, "fill_failed", None)
            return _result_from(result.get("value"))
        finally:
            await cdp.detach()
    finally:
        # Leave no marker behind, whatever the fill did.
        with contextlib.suppress(PlaywrightError):
            await locator.evaluate(
                "(el) => el.removeAttribute('data-max-fill')",
                timeout=timeout_ms,
            )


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
    Playwright failure around the evaluate is ``fill_failed``.
    """
    refusal = _origin_refusal(page.main_frame.url, host)
    if refusal is not None:
        return FillSecretResult(False, refusal, None)
    top_href = page.main_frame.url
    locator: Locator = await resolve_ref(page, ref, issued_refs, timeout_ms)
    try:
        return await _fill_isolated(page, locator, secret, top_href, timeout_ms)
    except _IsolatedWorldError as error:
        _LOG.warning(
            "fill_secret_isolated_failed",
            extra={"error": type(error).__name__},
        )
    except PlaywrightError as error:
        _LOG.warning(
            "fill_secret_isolated_failed",
            extra={"error": type(error).__name__},
        )
    try:
        raw = await locator.evaluate(_FILL_SCRIPT, {"secret": secret, "topHref": top_href})
    except PlaywrightError as error:
        _LOG.warning(
            "fill_secret_failed",
            extra={"error": type(error).__name__},
        )
        return FillSecretResult(False, "fill_failed", None)
    return _result_from(raw)


__all__ = ["FILL_SECRET_CODES", "FillSecretResult", "fill_secret_field"]
