"""Read one page into a raw snapshot, and close pages: thin Playwright adapters."""

import asyncio
import contextlib
import logging
from collections.abc import Sequence
from typing import TypedDict, cast

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from maxd.browser.driver.types import RawSnapshot
from maxd.browser.snapshot import SnapshotLine, filled_fields, parse_snapshot

_LOG = logging.getLogger(__name__)

_VIEWPORT_SCRIPT = """() => ({
  width: window.innerWidth,
  height: window.innerHeight,
  scrollX: window.scrollX,
  scrollY: window.scrollY,
  title: document.title.slice(0, 400),
})"""


class _PageView(TypedDict):
    width: int
    height: int
    scrollX: int
    scrollY: int
    title: str


# The DOM facts of every field that shows a value, in one evaluate per
# snapshot: only attributes, never the value itself. A password field,
# a current/new-password field, a one-time-code field, or any cc-*
# field is secret; the view hides its value (task 310). The walk
# covers the main document and every same-origin frame; a
# cross-origin frame cannot be read from here, so its fields are
# unmatched below and fail closed as secret. Each fact carries the
# field's box, rounded like the snapshot's, so the facts join back to
# their snapshot lines.
_SECRET_FACTS = """() => {
    const out = [];
    const walk = (doc) => {
        for (const el of doc.querySelectorAll('input, textarea, select')) {
            const rect = el.getBoundingClientRect();
            out.push({
                tag: (el.tagName || '').toLowerCase(),
                type: (el.getAttribute('type') || '').toLowerCase(),
                autocomplete: (el.getAttribute('autocomplete') || '').toLowerCase(),
                x: Math.round(rect.x), y: Math.round(rect.y),
                width: Math.round(rect.width), height: Math.round(rect.height),
            });
        }
        for (const frame of doc.querySelectorAll('iframe, frame')) {
            try { if (frame.contentDocument) walk(frame.contentDocument); } catch (e) {}
        }
    };
    walk(document);
    return out;
}"""

# Autocomplete tokens that mark a field secret, per the HTML standard;
# the attribute may carry a section token first, so any token counts.
_SECRET_AUTOCOMPLETE = frozenset({"current-password", "new-password", "one-time-code"})


class _FieldFacts(TypedDict):
    tag: str
    type: str
    autocomplete: str
    x: int
    y: int
    width: int
    height: int


def _is_secret_field_facts(facts: _FieldFacts) -> bool:
    """Whether a field's DOM facts mark it secret: a password type, a
    secret autocomplete token, or any cc-* autocomplete token."""
    if facts["type"] == "password":
        return True
    tokens = facts["autocomplete"].split()
    return bool(
        _SECRET_AUTOCOMPLETE & set(tokens) or any(token.startswith("cc-") for token in tokens)
    )


def _checked_facts(raw: object) -> list[_FieldFacts] | None:
    """The evaluate result as typed field facts, or ``None`` when its shape is wrong."""
    if not isinstance(raw, list):
        return None
    facts: list[_FieldFacts] = []
    for item in cast(list[object], raw):
        if not isinstance(item, dict):
            return None
        fields = cast(dict[str, object], item)
        tag, type_, autocomplete = fields.get("tag"), fields.get("type"), fields.get("autocomplete")
        if (
            not isinstance(tag, str)
            or not isinstance(type_, str)
            or not isinstance(autocomplete, str)
        ):
            return None
        box: list[int] = []
        for key in ("x", "y", "width", "height"):
            value = fields.get(key)
            if isinstance(value, bool) or not isinstance(value, int | float):
                return None
            box.append(int(value))
        facts.append(
            {
                "tag": tag,
                "type": type_,
                "autocomplete": autocomplete,
                "x": box[0],
                "y": box[1],
                "width": box[2],
                "height": box[3],
            }
        )
    return facts


async def _read_field_facts(page: Page, timeout_ms: int) -> list[_FieldFacts] | None:
    """The DOM facts of every field on the page, or ``None`` when they cannot be read."""
    try:
        # Page.evaluate takes no timeout; bound it here instead.
        raw: object = await asyncio.wait_for(
            page.evaluate(_SECRET_FACTS), timeout=timeout_ms / 1000
        )
        facts = _checked_facts(raw)
    except (PlaywrightError, TimeoutError) as error:
        _LOG.warning(
            "secret_field_facts_failed",
            extra={"error": type(error).__name__},
        )
        return None
    if facts is None:
        _LOG.warning("secret_field_facts_failed", extra={"error": "malformed facts"})
        return None
    return facts


def _match_secret_refs(filled: Sequence[SnapshotLine], facts: list[_FieldFacts]) -> frozenset[str]:
    """The refs of the filled fields the facts mark secret.

    A field whose facts cannot be read — no readable field at its
    box, or two fields sharing it — is secret: hiding a value that
    is not one only loses information, while showing a secret leaks
    it. A box shared by two filled fields is ambiguous the same way,
    so both are secret.
    """
    by_box: dict[tuple[int, int, int, int], list[_FieldFacts]] = {}
    for fact in facts:
        box = (fact["x"], fact["y"], fact["width"], fact["height"])
        by_box.setdefault(box, []).append(fact)
    box_counts: dict[tuple[int, int, int, int], int] = {}
    for line in filled:
        if line.box is None:
            continue
        box = (
            round(line.box.x),
            round(line.box.y),
            round(line.box.width),
            round(line.box.height),
        )
        box_counts[box] = box_counts.get(box, 0) + 1
    refs: set[str] = set()
    for line in filled:
        if line.ref is None:
            continue
        if line.box is None:
            refs.add(line.ref)
            continue
        box = (
            round(line.box.x),
            round(line.box.y),
            round(line.box.width),
            round(line.box.height),
        )
        matches = by_box.get(box, [])
        # No readable field at this box, or two fields sharing it:
        # fail closed, the value stays hidden.
        if not matches or box_counts.get(box, 0) > 1:
            refs.add(line.ref)
            continue
        if any(_is_secret_field_facts(match) for match in matches):
            refs.add(line.ref)
    return frozenset(refs)


async def secret_field_refs(page: Page, snapshot_text: str, timeout_ms: int) -> frozenset[str]:
    """The refs of the secret fields that show a value in ``snapshot_text``.

    Only fields with a value can leak one, so only those are checked —
    one evaluate for the whole snapshot. A field whose facts cannot be
    read — the evaluate failed, its shape is wrong, or its box matches
    no field the page let us read (a cross-origin frame, a field that
    moved) — is secret: hiding a value that is not one only loses
    information, while showing a secret leaks it. A box shared by two
    fields is ambiguous the same way, so both are secret.
    """
    lines = parse_snapshot(snapshot_text)
    filled = filled_fields(lines)
    if not filled:
        return frozenset()
    facts = await _read_field_facts(page, timeout_ms)
    if facts is None:
        return frozenset(line.ref for line in filled if line.ref is not None)
    return _match_secret_refs(filled, facts)


async def read_snapshot(page: Page, timeout_ms: int, served_from: str | None) -> RawSnapshot:
    """The raw AI aria snapshot, with viewport size, scroll offset and server address.

    The snapshot also carries the refs of the secret fields that show a
    value, so the view can hide them before the model reads it.
    """
    text = await page.aria_snapshot(mode="ai", boxes=True, timeout=timeout_ms)
    view = cast(_PageView, await page.evaluate(_VIEWPORT_SCRIPT))
    return RawSnapshot(
        text=text,
        url=page.url,
        title=view["title"],
        viewport_width=view["width"],
        viewport_height=view["height"],
        scroll_x=view["scrollX"],
        scroll_y=view["scrollY"],
        served_from=served_from,
        secret_refs=await secret_field_refs(page, text, timeout_ms),
    )


async def close_pages(pages: tuple[Page, ...]) -> None:
    """Close each page that is still open."""
    for page in pages:
        if not page.is_closed():
            # A crash or a lost browser may already have taken the page.
            with contextlib.suppress(PlaywrightError):
                await page.close()
