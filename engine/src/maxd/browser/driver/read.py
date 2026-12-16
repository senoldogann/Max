"""Open a run's tab, read a page into a raw snapshot, close pages: thin Playwright adapters.

A run's tab opens in the background (task 327): Chrome creates it behind the
tab the owner is on, so a run starting never brings Chrome to the front or
takes the owner's tab away. Playwright has no background open, so the tab is
created over CDP and picked up when Playwright attaches to it, by target id.
When no Chrome window exists at all, creating the target opens one; there
are no tab groups, and tabs are tracked per run (see ``RunPages``). If the
attach times out, or any step fails, the created target is closed again, so
no tab is left behind unrecorded.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass
from typing import Any, TypedDict, cast

from playwright.async_api import Browser, BrowserContext, Frame, Page
from playwright.async_api import Error as PlaywrightError

from maxd.action_identity import TARGET_CHANGED
from maxd.browser.driver.page_events import PageEvents
from maxd.browser.driver.secret_fields import FieldFacts, is_secret_field
from maxd.browser.driver.shutdown import bounded_step
from maxd.browser.driver.types import ApprovalTargetChangedError, BrowserDriverError, RawSnapshot
from maxd.browser.snapshot import SnapshotLine, filled_fields, parse_snapshot
from maxd.json_types import JsonObject
from maxd.local_network import served_locally
from maxd.teardown import finish_teardown, start_or_cleanup

type _Send = Callable[[str, JsonObject], Awaitable[JsonObject]]

_LOG = logging.getLogger(__name__)

#: Teardown bounds (task 502): a page close gets the context close's
#: budget; each target-close step is a CDP round trip over the pipe and
#: gets the driver stop's. A peer that never answers cannot stall the
#: caller, and the remaining steps still run.
PAGE_CLOSE_TIMEOUT_SECONDS = 5.0
TARGET_CLOSE_TIMEOUT_SECONDS = 1.0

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
# snapshot: only attributes, never the value itself. A field the shared
# secret rule names (``secret_fields.is_secret_field``: a password type,
# a current/new-password or one-time-code autocomplete, or a name like
# "Şifre" or "One-time code"), or any cc-* field, is secret; the view
# hides its value (tasks 310, 359). The walk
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


class _FieldFacts(TypedDict):
    tag: str
    type: str
    autocomplete: str
    x: int
    y: int
    width: int
    height: int


def _is_secret_field_facts(line: SnapshotLine, facts: _FieldFacts) -> bool:
    """Whether a filled field is secret in the view.

    One rule with the typing guard: the DOM facts plus the snapshot
    line's role and accessible name go to ``is_secret_field``, so a
    plain text field named "Şifre" hides its value here exactly as
    typing into it is refused (task 359). The cc-* autocomplete tokens
    are this view's own extra, kept out of the shared rule on purpose:
    card fields are the vault's payment path, and the shared rule
    refusing to type into them would change that path's semantics,
    while hiding a card value the owner typed only loses information.
    """
    tokens = facts["autocomplete"].split()
    if any(token.startswith("cc-") for token in tokens):
        return True
    return is_secret_field(
        FieldFacts(
            tag=facts["tag"],
            input_type=facts["type"],
            autocomplete=facts["autocomplete"],
            role=line.role,
            name=line.name,
        )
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
        if any(_is_secret_field_facts(line, match) for match in matches):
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


async def target_id(context: BrowserContext, page: Page) -> str:
    """The id Chrome gave this tab; a restarted Chrome gives it to no tab again."""
    session = await context.new_cdp_session(page)
    try:
        info = await cast(_Send, session.send)("Target.getTargetInfo", {})
    finally:
        await session.detach()
    target = info["targetInfo"]
    if not isinstance(target, dict) or not isinstance(target.get("targetId"), str):
        raise BrowserDriverError("the browser did not describe the run's tab")
    return cast(str, target["targetId"])


async def _close_target(
    browser: Browser, target_id: str, pending: BaseException | None = None
) -> None:
    """Close a target created for a run whose attach failed; it is not the run's tab.

    Every step finishes even if the caller is cancelled during the
    session creation or the detach (task 502): the session is created
    and detached either way, and the caller then sees its
    cancellation. ``pending`` is the error the caller is unwinding
    with, which a teardown failure never replaces.
    """
    await finish_teardown(_close_target_steps(browser, target_id), pending=pending)


async def _close_target_steps(browser: Browser, target_id: str) -> None:
    try:
        async with asyncio.timeout(TARGET_CLOSE_TIMEOUT_SECONDS):
            session = await browser.new_browser_cdp_session()
    except TimeoutError:
        _LOG.warning("browser_background_target_close_failed", extra={"error": "session timed out"})
        return
    try:
        async with asyncio.timeout(TARGET_CLOSE_TIMEOUT_SECONDS):
            await cast(_Send, session.send)("Target.closeTarget", {"targetId": target_id})
    except TimeoutError:
        _LOG.warning("browser_background_target_close_failed", extra={"error": "timed out"})
    except PlaywrightError as error:
        # The browser may already have dropped it; nothing is left to close.
        _LOG.warning("browser_background_target_close_failed", extra={"error": str(error)})
    finally:
        try:
            async with asyncio.timeout(TARGET_CLOSE_TIMEOUT_SECONDS):
                await session.detach()
        except TimeoutError:
            _LOG.warning("browser_background_target_detach_failed", extra={"error": "timed out"})


async def open_background_page(context: BrowserContext, timeout_ms: int) -> Page:
    """A new tab behind the current one, once Playwright has attached to it.

    Every error path closes the target created above, so a timed-out or
    cancelled open leaves no tab behind.
    """
    browser = context.browser
    if browser is None:
        raise BrowserDriverError("the browser is not connected")
    opened: asyncio.Queue[Page] = asyncio.Queue()
    listener = opened.put_nowait
    context.on("page", listener)
    created_id: str | None = None
    opened_page: Page | None = None
    pending: BaseException | None = None

    async def close_created(created: JsonObject) -> None:
        target = created.get("targetId")
        if isinstance(target, str):
            await _close_target(browser, target, asyncio.CancelledError())

    try:
        # Provisional ownership (task 724, finding 2): the session
        # and the target only exist once their calls return, so a
        # cancellation waits for the handle and then releases it
        # instead of losing it. The target id is recorded before
        # the creating session detaches, for the same reason.
        session = await start_or_cleanup(
            browser.new_browser_cdp_session(),
            lambda created: bounded_step(
                "tab_cdp_detach", created.detach(), TARGET_CLOSE_TIMEOUT_SECONDS
            ),
        )
        try:
            created = await start_or_cleanup(
                cast(
                    Coroutine[Any, Any, JsonObject],
                    cast(_Send, session.send)(
                        "Target.createTarget", {"url": "about:blank", "background": True}
                    ),
                ),
                close_created,
            )
            target = created.get("targetId")
            if not isinstance(target, str):
                raise BrowserDriverError("the browser did not describe the run's tab")
            created_id = target
        finally:
            await finish_teardown(
                bounded_step("tab_cdp_detach", session.detach(), TARGET_CLOSE_TIMEOUT_SECONDS)
            )
        async with asyncio.timeout(timeout_ms / 1000):
            while opened_page is None:
                page = await opened.get()
                if await target_id(context, page) == created_id:
                    opened_page = page
    except TimeoutError as error:
        pending = BrowserDriverError("the browser did not open the run's tab")
        pending.__cause__ = error
    except BaseException as error:
        pending = error
    context.remove_listener("page", listener)
    if opened_page is None and created_id is not None:
        await _close_target(browser, created_id, pending)
    if pending is not None:
        raise pending
    if opened_page is None:
        raise BrowserDriverError("the browser did not open the run's tab")
    return opened_page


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
    """Close each page that is still open.

    The caller has already forgotten these pages, so every one closes
    even if the caller is cancelled part way (task 502); each close is
    bounded, and the caller then sees its cancellation.
    """
    await finish_teardown(_close_each_page(pages))


async def _close_each_page(pages: tuple[Page, ...]) -> None:
    for page in pages:
        if not page.is_closed():
            # A crash or a lost browser may already have taken the page;
            # bounded_step logs that and moves on.
            await bounded_step("page_close", page.close(), PAGE_CLOSE_TIMEOUT_SECONDS)


async def close_left_targets(browser: Browser, left: frozenset[str]) -> int:
    """Close the page targets ``left`` names that this Chrome still has (task 559).

    Only those: a tab the ledger does not name is never touched. Returns
    how many were closed.
    """
    if not left:
        return 0
    closed = 0
    session = await browser.new_browser_cdp_session()
    try:
        answer = await cast(_Send, session.send)("Target.getTargets", {})
        infos = answer.get("targetInfos")
        for info in infos if isinstance(infos, list) else []:
            if not isinstance(info, dict):
                continue
            target = info.get("targetId")
            if isinstance(target, str) and target in left and info.get("type") == "page":
                await cast(_Send, session.send)("Target.closeTarget", {"targetId": target})
                closed += 1
    finally:
        with contextlib.suppress(PlaywrightError):
            await session.detach()
    return closed


MOVED_TO_LOCAL = (
    "error [local_network]: the page moved to an address on your local network, and Max "
    "did not read it; use browser_look to read it (Max checks the owner's permissions first)"
)


@dataclass(frozen=True, slots=True)
class ApprovedRead:
    url: str
    local: bool

    def verify(self, url: str, server: str | None) -> None:
        if not self.local and served_locally(url, server):
            raise ApprovalTargetChangedError(MOVED_TO_LOCAL)
        if url != self.url:
            raise ApprovalTargetChangedError(TARGET_CHANGED)


@contextlib.asynccontextmanager
async def guard_read(
    page: Page, events: PageEvents, approved: ApprovedRead
) -> AsyncGenerator[None]:
    """Reject even a navigation away and back while the read awaits Chrome."""
    moved = False

    def navigated(frame: Frame) -> None:
        nonlocal moved
        if frame is page.main_frame:
            moved = True

    async def verify() -> None:
        server = await events.served_from(page)
        approved.verify(page.url, server)
        if moved:
            raise ApprovalTargetChangedError(TARGET_CHANGED)

    page.on("framenavigated", navigated)
    try:
        await verify()
        yield
        await verify()
    finally:
        page.remove_listener("framenavigated", navigated)
