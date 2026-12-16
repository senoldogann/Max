"""The pure checks behind the vault fill (task 310).

Codes, the origin check and the result/facts parsing: no browser,
no secret. ``fill_secret`` is the adapter that runs them around the
isolated-world evaluate.
"""

from collections.abc import Callable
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
    "ElementFacts",
    "FillCheck",
    "FillSecretResult",
    "checked_facts",
    "origin_refusal",
    "result_from",
]
