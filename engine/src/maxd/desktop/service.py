"""A single desktop worker and native refs tied to the last issued view
and to the run that view was issued to (task 353)."""

import asyncio
import contextlib
from collections.abc import AsyncGenerator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from typing import Protocol, runtime_checkable

from maxd.action_identity import DESKTOP_TARGET_CHANGED, ActionIdentity, matches_identity
from maxd.desktop.escape_stop import input_scope
from maxd.desktop.input import OBSERVE_STEPS, Step
from maxd.desktop.pointer import PointerOverlay
from maxd.desktop.sight import Picture
from maxd.desktop.sight_binding import (
    PictureDriver,
    PictureRequest,
    approved_picture_snapshot,
    capture_while_hidden,
)
from maxd.desktop.types import (
    ACTION_STOPPED,
    APP_STEPS,
    EXPAND_MAX_AGE_SECONDS,
    EXPAND_STALE,
    WHOLE_APP_STEPS,
    DesktopError,
    Driver,
    LookBase,
    ResolvedApp,
    Snapshot,
    StepOutcome,
    Target,
    whole_app_identity,
)

# Re-exported for existing importers (split for the size limit, finding 12).
from maxd.desktop.types import MAX_BUNDLE_IDS as MAX_BUNDLE_IDS
from maxd.desktop.types import SELF_CONTROL_DENIED as SELF_CONTROL_DENIED
from maxd.desktop.types import DesktopRefusal as DesktopRefusal
from maxd.desktop.types import PreparedControl as PreparedControl
from maxd.desktop.types import hard_denied as hard_denied
from maxd.desktop.verify_text import visible_text_matches
from maxd.desktop.view import (
    DesktopView,
    RefTable,
    ViewLimits,
    ViewNode,
    build_view,
    expand_presentation,
    present,
    redacted_view,
    search_presentation,
)
from maxd.desktop.view.fence import LOOK_MAX_CHARS as LOOK_MAX_CHARS
from maxd.desktop.view.fence import fenced_view, presentation_budget
from maxd.desktop.window_root import focused_window_key


@runtime_checkable
class DragDriver(Protocol):
    def prepare_drag(
        self, snapshot: Snapshot, key: int, destination: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl: ...


class DesktopService:
    def __init__(
        self, driver: Driver, clock: Callable[[], float], pointer: PointerOverlay | None = None
    ) -> None:
        self._driver = driver
        #: Max's own coloured pointer while acting (task 607); ``None``
        #: where there is no desktop to draw on (tests, non-Mac).
        self.pointer = pointer
        self._clock = clock
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="desktop")
        self.actions = asyncio.Lock()
        self._snapshot: Snapshot | None = None
        self._view: DesktopView | None = None
        self._refs = RefTable()
        # Each issued ref with the run it was issued to: the service is
        # shared by all runs, so a ref only ever acts for its own run.
        # None is the bench scripts, which look without a run.
        self._issued: dict[str, str | None] = {}
        self._withdrawn: set[str] = set()
        self._recover_withdrawn = False
        self._expandable: set[str] = set()
        # Region refs the model has been shown in a skeleton of the current
        # window. Kept apart from ``_expandable``: an act clears expandable
        # (the held snapshot is stale) but not this, so the next look's diff
        # can make the regions still present expandable again.
        self._regions_shown: set[str] = set()
        self._base: LookBase | None = None
        self._epoch = 0
        self._closed = False

    @property
    def epoch(self) -> int:
        return self._epoch

    async def close(self) -> None:
        """Close the driver (its processes) and stop the worker, once.

        The driver's own ``close`` runs on the desktop worker, where all
        its methods run; a driver without one is simply dropped. A
        second close is a no-op (task 609 review finding 10).
        """
        if self.pointer is not None:
            await self.pointer.aclose()
        async with self.actions:
            if self._closed:
                return
            self._closed = True
            try:
                close = getattr(self._driver, "close", None)
                if callable(close):
                    await self._call(close)
            finally:
                await asyncio.to_thread(self._worker.shutdown)

    @contextlib.asynccontextmanager
    async def pointer_hidden(self) -> AsyncGenerator[None]:
        """The agent pointer off screen for a screenshot the model is
        shown (task 607): a model capture wraps itself in this, so the
        arrow is never in the picture, whatever bundle exclusion the
        capture also applies. The owner's live view does not."""
        if self.pointer is None:
            yield
        else:
            async with self.pointer.hidden():
                yield

    async def _call[T](self, call: Callable[[], T]) -> T:
        # Copy the caller's context so step timing reaches the worker's settle wait.
        context = copy_context()
        return await asyncio.get_running_loop().run_in_executor(self._worker, context.run, call)

    def invalidate(self) -> None:
        self._epoch += 1
        self._snapshot = None
        self._view = None
        self._issued.clear()
        self._withdrawn.clear()
        self._recover_withdrawn = False
        self._expandable.clear()
        self._regions_shown.clear()
        self._base = None

    async def model_picture(self, request: PictureRequest, allowed: Callable[[], bool]) -> Picture:
        """Internal only. The caller must gate the same run, app and epoch."""
        driver = self._driver
        if not isinstance(driver, PictureDriver):
            raise DesktopError("The installed desktop driver does not support Mac pictures.")

        def approved() -> Snapshot:
            return approved_picture_snapshot(
                request,
                base=self._base,
                snapshot=self._snapshot,
                epoch=self._epoch,
                now=self._clock(),
                allowed=lambda: not self._closed and allowed(),
            )

        async def capture() -> Picture:
            snapshot = approved()
            return await self._call(
                lambda: driver.model_picture(snapshot, read_text=request.read_text)
            )

        async with self.actions:
            _ = approved()
            picture = await capture_while_hidden(self.pointer_hidden(), capture)
            _ = approved()
            return picture

    async def identify(self, app: str | None) -> str:
        return await self._call(lambda: self._driver.identify(app))

    async def resolve_open(self, app: str) -> ResolvedApp:
        """The app an open step's selector resolves to, launching nothing.

        The permission gate runs on this resolved ID, never on the raw
        selector Launch Services would resolve case-insensitively or by
        name (task 323); the name rides along for the approval card.
        """
        return await self._call(lambda: self._driver.resolve_open(app))

    async def hold_front(self, run_id: str) -> ResolvedApp:
        """Hold the live front app as this run's own whole-app target (task 691).

        An instant run has no model to read a look, so the service reads the
        window itself and presents nothing: no tool result carries it, so the
        taint rule is untouched. The returned bundle and shown name come from
        the front application's metadata, never from the window's content.
        """
        await self.look(None, run_id, str)
        snapshot = self._snapshot
        if snapshot is None:
            raise DesktopError("There is no front Mac app.")
        return await self.resolve_open(snapshot.app)

    async def look(self, app: str | None, run_id: str | None, redact: Callable[[str], str]) -> str:
        """Read an app and present it: a skeleton when the window is dense, a
        diff on a repeat look at the same window within ``run_id``, else the
        full view. Without a ``run_id`` every look is a first look, so bench
        scripts that search the view never get a diff. ``redact`` (the run's
        filled secrets) runs on every full label and value before the
        presentation clips them (task 639)."""
        previous, previous_issued = self._base, frozenset(self._issued)
        previous_regions = frozenset(self._regions_shown)
        withdrawn, recover = frozenset(self._withdrawn), self._recover_withdrawn
        self.invalidate()
        snapshot = await self._call(lambda: self._driver.read(app))
        limits = ViewLimits(max_chars=presentation_budget(snapshot.app))
        view, refs = build_view(snapshot.root, limits, self._refs)
        # Keep the counter forever, but keep only keys visible in this snapshot.
        self._refs = RefTable({n.key: n.ref for n in view.nodes}, refs.next_ref)
        view = replace(view, truncated=view.truncated or snapshot.truncated)
        same_window = (
            previous is not None
            and run_id is not None
            and previous.run_id == run_id
            and previous.app == snapshot.app
            and previous.pid == snapshot.pid
            and previous.root_key == focused_window_key(snapshot.root)
        )
        diff_base = previous if same_window and not recover else None
        shown = redacted_view(view, redact)
        presentation = present(
            shown,
            None if diff_base is None else redacted_view(diff_base.view, redact),
            diff_base.skeleton_presented if diff_base is not None else False,
            previous_issued if same_window else frozenset(),
            previous_regions if same_window else frozenset(),
        )
        if same_window:
            withdrawn |= presentation.withdrawn
            if presentation.kind == "diff" and not presentation.has_changes and withdrawn:
                presentation = present(shown, None, False, frozenset(), frozenset())
            still_present = {f"a{node.ref}" for node in view.nodes}
            self._withdrawn = (set(withdrawn) & still_present) - presentation.issued
        self._snapshot, self._view = snapshot, view
        self._issued = dict.fromkeys(presentation.issued, run_id)
        self._expandable = set(presentation.expandable)
        self._regions_shown = (
            set(previous_regions | presentation.expandable)
            if same_window
            else set(presentation.expandable)
        )
        self._base = LookBase(
            run_id,
            snapshot.app,
            snapshot.pid,
            focused_window_key(snapshot.root),
            view,
            presentation.skeleton_presented,
            self._clock(),
        )
        return fenced_view(snapshot.app, presentation, view.truncated)

    async def search(
        self, app: str, run_id: str | None, query: str, redact: Callable[[str], str]
    ) -> str:
        """Read an app and search the full captured view for ``query``
        (task 354): the same capture path as :meth:`look`, so the refs
        shown are current and actable for ``run_id``, and elements a
        skeleton left out are found. Only the shown hits are issued. A
        search is not a look: it leaves no diff base and nothing
        expandable, so the next look presents the window whole instead
        of diffing against a view the model never saw. ``redact`` is the
        run's secret redaction, applied to every full label and value
        before matching and before a hit line clips them, the same redacted
        view the look presents (task 639), so neither a hit nor the count
        shows any part of a filled value."""
        self.invalidate()
        snapshot = await self._call(lambda: self._driver.read(app))
        limits = ViewLimits(max_chars=presentation_budget(snapshot.app))
        view, refs = build_view(snapshot.root, limits, self._refs)
        self._refs = RefTable({n.key: n.ref for n in view.nodes}, refs.next_ref)
        view = replace(view, truncated=view.truncated or snapshot.truncated)
        presentation = search_presentation(redacted_view(view, redact), query, redact)
        self._snapshot, self._view = snapshot, view
        self._issued = dict.fromkeys(presentation.issued, run_id)
        return fenced_view(snapshot.app, presentation, view.truncated)

    async def expand(
        self, app: str | None, run_id: str | None, ref: str, redact: Callable[[str], str]
    ) -> str:
        """Read inside region ``ref`` of the skeleton the same run was last
        shown, from the snapshot already held: no new accessibility walk. The
        caller has already gated ``app`` as the app that skeleton came from,
        but the same app may have another window in front by now, so the
        current window's key must still be the snapshot's root key."""
        base, snapshot, view = self._base, self._snapshot, self._view
        if (
            base is None
            or snapshot is None
            or view is None
            or run_id is None
            or base.run_id != run_id
            or snapshot.app != app
            or self._clock() - base.taken_at > EXPAND_MAX_AGE_SECONDS
        ):
            raise DesktopError(EXPAND_STALE)
        if await self._call(lambda: self._driver.window_key(app)) != base.root_key:
            raise DesktopError(EXPAND_STALE)
        presentation = expand_presentation(
            redacted_view(view, redact), ref, frozenset(self._issued), frozenset(self._expandable)
        )
        if presentation is None:
            raise DesktopError("Expand a region reference from the latest skeleton view.")
        self._issued = dict.fromkeys(presentation.issued, run_id)
        self._expandable = set(presentation.expandable)
        self._regions_shown |= presentation.expandable
        self._withdrawn.difference_update(presentation.issued)
        return fenced_view(snapshot.app, presentation, view.truncated)

    def resolve(self, step: Step, run_id: str | None) -> Target:
        if step.action in APP_STEPS and step.app is not None:
            return Target(step.app, step.action, None, None, self._epoch, None)
        snapshot, view = self._snapshot, self._view
        if snapshot is None or view is None:
            raise DesktopError("Look at the app before using a desktop reference.")
        if step.action in WHOLE_APP_STEPS:
            # Whole-app steps act on the looked-at app, so the look must
            # be this run's own (task 691): another run's snapshot never
            # becomes this run's target.
            if self._base is None or self._base.run_id != run_id:
                raise DesktopError("Look at this app in the current run first.")
            name = step.path[-1] if step.path is not None else None
            return Target(snapshot.app, step.action, None, snapshot, self._epoch, name)
        if step.action in OBSERVE_STEPS:
            if self._base is None or self._base.run_id != run_id:
                raise DesktopError("Look at this app in the current run first.")
            return Target(snapshot.app, step.action, None, snapshot, self._epoch, None)
        node = self._issued_node(view, step.ref, run_id)
        destination = (
            self._issued_node(view, step.to_ref, run_id) if step.action == "drag" else None
        )
        return Target(snapshot.app, step.action, node, snapshot, self._epoch, None, destination)

    def point_target(self, ref: str, run_id: str | None) -> Target:
        """The element a guide points at (task 692): an issued ref of
        this run's latest look or search, stale or withdrawn refused
        exactly as an act's ref is. Pointing operates nothing, so a
        disabled or secure element may still be shown."""
        snapshot, view = self._snapshot, self._view
        if snapshot is None or view is None:
            raise DesktopError("Look at the app before using a desktop reference.")
        node = self._issued_node(view, ref, run_id, operate=False)
        return Target(snapshot.app, "look", node, snapshot, self._epoch, node.label or None)

    def _issued_node(
        self, view: DesktopView, ref: str | None, run_id: str | None, operate: bool = True
    ) -> ViewNode:
        if ref not in self._issued or self._issued[ref] != run_id:
            if ref in self._withdrawn:
                self._recover_withdrawn = True
            raise DesktopError("Look again and use a reference from the latest desktop view.")
        for node in view.nodes:
            if f"a{node.ref}" == ref:
                if operate and (node.secure() or not node.enabled):
                    raise DesktopError("This desktop control cannot be operated.")
                return node
        raise DesktopError("Look again and use a reference from the latest desktop view.")

    def _checked_snapshot(self, snapshot: Snapshot, live: Callable[[], bool]) -> Snapshot:
        if not live():
            raise DesktopError(ACTION_STOPPED)
        fresh = self._driver.read(snapshot.app)
        if fresh.pid != snapshot.pid or focused_window_key(fresh.root) != focused_window_key(
            snapshot.root
        ):
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        if not live():
            raise DesktopError(ACTION_STOPPED)
        return fresh

    async def check_expectations(
        self, snapshot: Snapshot, expected: tuple[str, ...], live: Callable[[], bool]
    ) -> None:
        fresh = await self._call(lambda: self._checked_snapshot(snapshot, live))
        if any(visible_text_matches(fresh.root, text) for text in expected):
            raise DesktopError("The expected text was already visible before the batch.")

    async def _observe(self, snapshot: Snapshot, step: Step, live: Callable[[], bool]) -> None:
        if step.action == "wait":
            await asyncio.sleep(step.seconds or 0)
            if not await self._call(live):
                raise DesktopError(ACTION_STOPPED)
            return
        fresh = await self._call(lambda: self._checked_snapshot(snapshot, live))
        if not step.text or not visible_text_matches(fresh.root, step.text):
            raise DesktopError("The expected text was not visible after the action.")

    async def restore_focus(self) -> str | None:
        """Put the owner's app back in front after a focus step; its bundle or None."""
        return await self._call(self._driver.restore_focus)

    async def apply(self, target: Target, step: Step) -> StepOutcome:
        return await self.apply_checked(target, step, None)

    async def apply_checked(
        self, target: Target, step: Step, live: Callable[[], bool] | None, *, tainted: bool = False
    ) -> StepOutcome:
        """Run one approved step: a focus or open step reports the bundle it
        brought forward, an input step the path it took."""

        def still_live() -> bool:
            return live is None or live()

        def require_live() -> None:
            # Only called inside ``bring_in``/``perform`` below, which
            # run on the desktop worker thread: ``live`` re-reads the
            # gate's database and must stay off the event loop.
            if not still_live():
                raise DesktopError(ACTION_STOPPED)

        if target.epoch != self._epoch:
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        snapshot = target.snapshot
        if snapshot is not None and tainted:
            snapshot = replace(snapshot, tainted_input=True)
        if snapshot is not None and step.action in OBSERVE_STEPS:
            await self._observe(snapshot, step, still_live)
            return StepOutcome()
        if snapshot is not None and target.node is None:
            note = await self._apply_whole_app(snapshot, target.app, step, still_live)
            return StepOutcome(path_note=note)
        if snapshot is None or target.node is None:
            self.invalidate()

            def bring_in() -> str:
                require_live()
                with input_scope():
                    if step.action == "open":
                        return self._driver.open(target.app, still_live)
                    return self._driver.focus(target.app)

            return StepOutcome(focused=await self._call(bring_in))
        node = target.node
        destination = target.destination
        fields = (destination.role, destination.label) if destination else ()
        approved = ActionIdentity(target.app, node.role, node.label, fields)

        def perform() -> str | None:
            current = self._prepare_control(snapshot, node, destination, step, still_live)
            if not matches_identity(approved, current.identity):
                raise DesktopError(DESKTOP_TARGET_CHANGED)
            require_live()
            with input_scope():
                return current.act()

        try:
            note = await self._call(perform)
        except (Exception, asyncio.CancelledError):
            self.invalidate()
            raise
        # The act changed the app, so the held snapshot no longer shows what
        # an expansion would read: regions stop being expandable until a
        # fresh look. ``_regions_shown`` is kept, so that look's diff can
        # make the regions still present expandable again from its fresh
        # snapshot. The batch's remaining steps were resolved before the
        # first one ran, so they are unaffected.
        self._expandable.clear()
        return StepOutcome(path_note=note)

    def _prepare_control(
        self,
        snapshot: Snapshot,
        node: ViewNode,
        destination: ViewNode | None,
        step: Step,
        live: Callable[[], bool],
    ) -> PreparedControl:
        if destination is None:
            return self._driver.prepare(snapshot, node.key, step, live)
        if not isinstance(self._driver, DragDriver):
            raise DesktopError("This desktop does not support a drag between references.")
        return self._driver.prepare_drag(snapshot, node.key, destination.key, step, live)

    async def _apply_whole_app(
        self, snapshot: Snapshot, app: str, step: Step, live: Callable[[], bool]
    ) -> str | None:
        """Run an approved menu or key_combo step on the looked-at app."""
        approved = whole_app_identity(app, step)

        def perform() -> str | None:
            current = self._driver.prepare_app(snapshot, step, live)
            if not matches_identity(approved, current.identity):
                raise DesktopError(DESKTOP_TARGET_CHANGED)
            if not live():
                raise DesktopError(ACTION_STOPPED)
            with input_scope():
                return current.act()

        try:
            return await self._call(perform)
        except (Exception, asyncio.CancelledError):
            self.invalidate()
            raise
