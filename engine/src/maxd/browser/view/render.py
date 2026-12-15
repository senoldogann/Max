"""The pure view: one raw driver snapshot plus the previous view, as the model reads it.

The pipeline is the snapshot package's, composed in the architecture's order:
fold a collapsed dropdown's options onto its line, keep the viewport (plus its
margin), strip the wrappers, put overlays first, diff against the previous view
when that is clearly smaller, and fit the whole fenced result to the character
budget. Page text only ever leaves inside ``fence_untrusted``.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace

from maxd.browser.driver.types import RawSnapshot
from maxd.browser.snapshot import (
    VIEW_BUDGET_CHARS,
    VIEWPORT_MARGIN_PX,
    Box,
    SnapshotLine,
    ViewDiff,
    diff_views,
    fence_untrusted,
    find_lines,
    fit_to_budget,
    fold_options,
    hide_values,
    link_lines,
    overlay_lines,
    parse_snapshot,
    prefer_diff,
    render_diff,
    render_lines,
    viewport_filter,
)
from maxd.browser.snapshot.links import Viewport, page_links

_MAX_TITLE_CHARS = 300


@dataclass(frozen=True, slots=True)
class PreviousView:
    """The diff base a caller keeps between observations: the full budgeted body
    (before fencing) and the URL it was read at."""

    url: str
    body: str


@dataclass(frozen=True, slots=True)
class RenderedView:
    """What the model reads, the diff base to keep for next time, and whether
    ``text`` is a diff of the previous view rather than the full view."""

    text: str
    previous: PreviousView
    is_diff: bool


@dataclass(frozen=True, slots=True)
class RenderedFind:
    """What ``browser_find`` reads, and the refs it showed, so the adapter can
    make exactly those refs actable."""

    text: str
    refs: tuple[str, ...]


def redacted_snapshot(snapshot: RawSnapshot, redact: Callable[[str], str]) -> RawSnapshot:
    """``snapshot`` with its page text and title passed through ``redact`` in full.

    The view clips a line, a title and a find hit, so a filled secret is
    redacted before any of that: redacting the clipped result afterwards
    misses a value cut at the clip and shows its prefix (task 639). The URL
    stays as read: the gate and the diff base compare it.
    """
    return replace(snapshot, text=redact(snapshot.text), title=redact(snapshot.title))


def _compose(lines: tuple[SnapshotLine, ...], width: int, height: int) -> str:
    """The rendered lines with any overlay (dialog, consent banner) first: what
    stands in front of the page takes the clicks until it is answered."""
    overlay, count = overlay_lines(lines, width, height)
    if count == 0:
        return render_lines(lines)
    overlay_ids: set[int] = {id(line) for line in overlay}
    rest: tuple[SnapshotLine, ...] = tuple(line for line in lines if id(line) not in overlay_ids)
    parts: list[str] = [f"# overlay first ({count} open):", render_lines(overlay), "# page:"]
    page: str = render_lines(rest)
    if page:
        parts.append(page)
    return "\n".join(part for part in parts if part)


_SCROLL_NOTE = "scroll with browser_act; its result shows what comes into view"
_NARROWER_NOTE = "search with narrower text"
_LINKS_NOTE = "search the links with browser_find"


def _fit(body: str, available: int, cut_note: str) -> str:
    """``body`` cut at a line boundary to ``available`` characters, saying how
    many lines the budget dropped instead of dropping them silently."""
    fitted, dropped = fit_to_budget(body, max(available, 0))
    if dropped == 0:
        return fitted
    for _ in range(3):
        note: str = (
            f"# truncated: {dropped} more lines beyond the "
            f"{VIEW_BUDGET_CHARS}-character budget; {cut_note}"
        )
        fitted, dropped = fit_to_budget(body, max(available - len(note) - 1, 0))
        if len(fitted) + 1 + len(note) <= available:
            return f"{fitted}\n{note}" if fitted else note
    return fitted


def _fenced(url: str, body: str, nonce: str, cut_note: str) -> str:
    """``body`` fenced as untrusted, fitted so the fenced result as a whole
    stays within the budget (the fence itself counts)."""
    available: int = VIEW_BUDGET_CHARS - len(fence_untrusted(url, "", nonce))
    text: str = fence_untrusted(url, _fit(body, available, cut_note), nonce)
    while len(text) > VIEW_BUDGET_CHARS and available > 0:
        # Fencing can grow the body (a closing tag written by the page is
        # broken), so refit by the overflow until the result fits.
        available -= len(text) - VIEW_BUDGET_CHARS
        text = fence_untrusted(url, _fit(body, available, cut_note), nonce)
    return text


def _full_body(snapshot: RawSnapshot) -> str:
    # Secret-field values are hidden before anything else sees them:
    # the view, the diff base and the find below all read hidden lines,
    # so a filled (or owner-typed) password never reaches the model.
    lines: tuple[SnapshotLine, ...] = viewport_filter(
        fold_options(hide_values(parse_snapshot(snapshot.text), snapshot.secret_refs)),
        snapshot.viewport_width,
        snapshot.viewport_height,
        VIEWPORT_MARGIN_PX,
    )
    header: str = (
        f"# viewport {snapshot.viewport_width}x{snapshot.viewport_height}, "
        f"scroll {snapshot.scroll_x},{snapshot.scroll_y}"
    )
    # A browser tab title is useful even when there is no visible heading.
    # This metadata belongs inside the same untrusted fence as the page.
    title: str = " ".join(snapshot.title.split())
    if title:
        if len(title) > _MAX_TITLE_CHARS:
            title = title[: _MAX_TITLE_CHARS - 1] + "…"
        header += f"\n# document title: {title}"
    composed: str = _compose(lines, snapshot.viewport_width, snapshot.viewport_height)
    return f"{header}\n{composed}" if composed else header


def render_view(snapshot: RawSnapshot, previous: PreviousView | None, nonce: str) -> RenderedView:
    """One raw snapshot as the model reads it.

    The full budgeted view when there is no previous view or the page changed
    URL; otherwise the settled diff when ``prefer_diff`` says it is clearly
    smaller than the full view, and the full view when it is not. The returned
    ``previous`` is always the current full view, so the next diff is against
    what the page is now, not against an older diff.
    """
    body: str = _full_body(snapshot)
    current: PreviousView = PreviousView(
        url=snapshot.url, body=_fit(body, _body_budget(snapshot, nonce), _SCROLL_NOTE)
    )
    if previous is None or previous.url != snapshot.url:
        return RenderedView(
            text=_fenced(snapshot.url, current.body, nonce, _SCROLL_NOTE),
            previous=current,
            is_diff=False,
        )
    diff: ViewDiff = diff_views(previous.body, current.body)
    if not prefer_diff(diff, current.body):
        return RenderedView(
            text=_fenced(snapshot.url, current.body, nonce, _SCROLL_NOTE),
            previous=current,
            is_diff=False,
        )
    return RenderedView(
        text=_fenced(snapshot.url, render_diff(diff), nonce, _SCROLL_NOTE),
        previous=current,
        is_diff=True,
    )


def render_redacted(
    snapshot: RawSnapshot,
    previous: PreviousView | None,
    nonce: str,
    redact: Callable[[str], str],
) -> RenderedView:
    """``render_view`` of the redacted snapshot against the redacted diff base.

    The base is redacted again with the run's current secrets, so a value
    filled since it was kept reads the same on both sides of the diff
    (task 639).
    """
    base = None if previous is None else replace(previous, body=redact(previous.body))
    return render_view(redacted_snapshot(snapshot, redact), base, nonce)


def _body_budget(snapshot: RawSnapshot, nonce: str) -> int:
    """Characters the unfenced body may use so the fenced result fits the budget."""
    return VIEW_BUDGET_CHARS - len(fence_untrusted(snapshot.url, "", nonce))


_FIND_LIMIT = 30


def _limit_note(count: int) -> str:
    """Says a find list stopped at its limit, so the model knows there may be more."""
    if count < _FIND_LIMIT:
        return ""
    return f" (the first {_FIND_LIMIT}; there may be more)"


def render_find(
    snapshot: RawSnapshot, needle: str, nonce: str, redact: Callable[[str], str]
) -> RenderedFind:
    """The lines and links of the whole page that contain ``needle``.

    Unlike the budgeted view this searches past the viewport and the
    truncation point, so a control the view dropped can still be found by
    name. At most ``_FIND_LIMIT`` lines and ``_FIND_LIMIT`` links, fenced as
    untrusted and fitted to the same budget as a view.
    """
    lines = fold_options(hide_values(parse_snapshot(snapshot.text), snapshot.secret_refs))
    hits = find_lines(lines, needle, _FIND_LIMIT)
    links = link_lines(lines, snapshot.url, needle, _FIND_LIMIT, redact)
    if not hits and not links:
        body = "# no matches on this page; try different text, or browser_look"
    else:
        lines_note = _limit_note(len(hits))
        links_note = _limit_note(len(links))
        header = (
            f"# {len(hits)} matching lines{lines_note}, {len(links)} matching links{links_note}"
        )
        parts = [header, *hits]
        if links:
            parts += ["# links:", *links]
        body = "\n".join(parts)
    text = _fenced(snapshot.url, body, nonce, _NARROWER_NOTE)
    # Only refs that survived the budget fit are shown, so only those are actable.
    shown = [line.ref for line in parse_snapshot(text) if line.ref is not None]
    link_refs = {link.split(maxsplit=1)[0] for link in links}
    shown += [
        line.split(maxsplit=1)[0]
        for line in text.splitlines()
        if " -> " in line and line.split(maxsplit=1)[0] in link_refs
    ]
    return RenderedFind(text=text, refs=tuple(dict.fromkeys(shown)))


def render_links(
    snapshot: RawSnapshot, limit: int, nonce: str, redact: Callable[[str], str]
) -> RenderedFind:
    """Every web link of the whole page as ``ref  text -> URL``, marked when outside
    the viewport; links the hiding rules catch are counted, not listed (see
    ``snapshot.links``).
    Fenced as untrusted and fitted to the view's budget; only the refs that
    survived the fit are returned as shown."""
    viewport = Viewport(
        snapshot.viewport_width,
        snapshot.viewport_height,
        snapshot.scroll_x,
        snapshot.scroll_y,
        None
        if snapshot.unreachable_links is None
        else tuple(Box(*box) for box in snapshot.unreachable_links),
    )
    found = page_links(parse_snapshot(snapshot.text), snapshot.url, viewport, limit, redact)
    if not found.links:
        body = "# no visible web links on this page"
    else:
        more = f", the first {len(found.links)}" if found.total > len(found.links) else ""
        header = f"# {found.total} links{more}; [off view] means scroll to see it first"
        rows = [
            f"{link.ref}  {link.label} -> {link.url}{'' if link.in_view else ' [off view]'}"
            for link in found.links
        ]
        body = "\n".join([header, *rows])
    if found.hidden:
        body += f"\n# {found.hidden} hidden links left out"
    text = _fenced(snapshot.url, body, nonce, _LINKS_NOTE)
    listed = {link.ref for link in found.links}
    shown = [
        line.split(maxsplit=1)[0]
        for line in text.splitlines()
        if " -> " in line and line.split(maxsplit=1)[0] in listed
    ]
    return RenderedFind(text=text, refs=tuple(dict.fromkeys(shown)))
