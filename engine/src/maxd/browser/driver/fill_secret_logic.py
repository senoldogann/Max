"""The pure checks behind the vault fill (task 310).

Codes, the origin check and the result/facts parsing: no browser,
no secret. ``fill_secret`` is the adapter that runs them around the
isolated-world evaluate.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TypedDict, cast
from urllib.parse import urlsplit

from maxd.net.addresses import browser_host

#: The last-moment check the service passes in: ``"owner_control"``
#: or ``"run_ended"`` when the fill must not happen, else ``None``.
#: It is called right after the isolated world is created and
#: immediately before the call that carries the secret, with no
#: await in between, so a Stop, a Block or an owner takeover during
#: the snapshot that resolved the field still refuses the fill.
type FillCheck = Callable[[], str | None]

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
        "changed",
        "payment_changed",
        "wrong_field",
        "not_visible",
        "fill_mismatch",
        "fill_failed",
    }
)


class ElementFacts(TypedDict):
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


def origin_refusal(url: str, host: str) -> str | None:
    """The refusal code for a top-level URL that is not the entry's origin, or ``None``.

    The origin is scheme, host and port: a page on another port is
    another origin, even on the same host. Checked in Python from the
    browser's URL, never from a value page script could forge. The
    vault tool runs it before the gate, so the gate only judges a
    fill that could land on the page it names.
    """
    try:
        parsed = urlsplit(url)
    except ValueError:
        return "bad_frame"
    if parsed.scheme in ("about", "data", "blob", ""):
        return "bad_frame"
    if parsed.scheme != "https":
        return "not_https"
    try:
        page_host = browser_host(parsed.hostname or "")
        entry_host = browser_host(host)
    except (UnicodeError, ValueError):
        return "host_mismatch"
    if page_host != entry_host:
        return "host_mismatch"
    try:
        port = parsed.port
    except ValueError:
        return "bad_port"
    if port is not None and port != 443:
        return "bad_port"
    return None


def result_from(raw: object) -> FillSecretResult:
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


def checked_facts(raw: object) -> ElementFacts | None:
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


__all__ = [
    "FILL_SECRET_CODES",
    "PROCESSOR_DOMAINS",
    "ElementFacts",
    "FillCheck",
    "FillSecretResult",
    "amount_as_shown",
    "checked_facts",
    "origin_refusal",
    "processor_frame_allowed",
    "processor_frame_refusal",
    "result_from",
]


#: The fixed payment processors whose cross-origin card iframes may host
#: a card field (task 311, docs/vault.md (b)): Stripe, Adyen, Braintree.
#: A subdomain of one of these registrable domains, over https on the
#: default port, and nothing else — a lookalike suffix never matches.
PROCESSOR_DOMAINS = ("stripe.com", "adyen.com", "braintreegateway.com")


def processor_frame_allowed(url: str) -> bool:
    """Whether ``url`` is a fixed payment-processor frame (task 311)."""
    try:
        parsed = urlsplit(url)
        port = parsed.port
        host = browser_host(parsed.hostname or "")
    except (UnicodeError, ValueError):
        return False
    if parsed.scheme != "https" or (port is not None and port != 443):
        return False
    return any(host == domain or host.endswith("." + domain) for domain in PROCESSOR_DOMAINS)


def processor_frame_refusal(
    frame_url: str,
    is_main_frame: bool,
    ancestor_urls: Sequence[str],
    host: str,
    approved_frame_host: str | None,
) -> str | None:
    """The refusal when a card field's frame is not the approved processor frame.

    The owner approved one frame host (task 311). At fill time the
    field's frame must still be a fixed processor frame on exactly
    that host, and every frame between it and the top page must be
    same-origin with the merchant host: a processor frame that a
    foreign frame embeds (set up with the attacker's own key) is
    refused, however legitimate its own URL looks. A missing approved
    host, or the main frame, never matches.
    """
    if approved_frame_host is None or is_main_frame:
        return "cross_origin_frame"
    if not processor_frame_allowed(frame_url):
        return "cross_origin_frame"
    if urlsplit(frame_url).hostname != approved_frame_host:
        return "cross_origin_frame"
    for ancestor_url in ancestor_urls:
        if origin_refusal(ancestor_url, host) is not None:
            return "cross_origin_frame"
    return None


_AMOUNT = re.compile(
    r"(?:€|\$|£|₺|EUR|USD|GBP|TRY)\s?\d[\d.,]*"
    r"|\d[\d.,]*\s?(?:€|\$|£|₺|EUR|USD|GBP|TRY)",
    re.IGNORECASE,
)
_TOTAL_LINE = re.compile(r"\b(?:total|amount due|balance due|payment due|pay)\b", re.IGNORECASE)


def amount_as_shown(page_text: str) -> str | None:
    """The amount the page shows for this payment, or ``None`` (task 311).

    Only a line that names a total or the pay action counts, and only
    when every such line names the same amount: a stray price, or two
    different totals, is not an amount Max may put on the approval
    card. The text is returned exactly as shown, never reformatted.
    """
    found = {
        match.group(0).strip().rstrip(".,;:")
        for line in page_text.splitlines()
        if _TOTAL_LINE.search(line)
        for match in _AMOUNT.finditer(line)
    }
    return found.pop() if len(found) == 1 else None
