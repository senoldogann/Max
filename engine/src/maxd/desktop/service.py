"""A single desktop worker and native refs tied to the last issued view."""

import asyncio
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from secrets import token_hex
from typing import Protocol

from maxd.action_identity import DESKTOP_TARGET_CHANGED, ActionIdentity, matches_identity
from maxd.desktop.input import Step
from maxd.desktop.view import (
    AxNode,
    DesktopView,
    RefTable,
    ViewLimits,
    ViewNode,
    build_view,
    render,
)

ACTION_STOPPED = "This run has ended. The action was not taken."


class DesktopError(RuntimeError):
    """A safe, user-facing desktop error."""


#: Max's own bundle ids, named once: desktop_act against either is
#: hard-denied at the gate and again, by bundle id and pid, right before
#: native input, whatever the policy or an approval says
#: (docs/permissions.md). Max merely being in front is not refused: the
#: target comes forward for the input (task 208). The agent id is
#: MaxAgent's, the launcher that starts maxd (apps/agent/).
MAX_BUNDLE_IDS: tuple[str, str] = ("dev.senoldogan.max", "dev.senoldogan.max.agent")
#: Only for a target that is Max itself, so "do not retry" stays true.
SELF_CONTROL_DENIED = "Max cannot control itself. Do not retry this or an equivalent action."
#: Steps that name an app instead of a ref, and bring it to the front. Each
#: runs on its own, never in a batch.
APP_STEPS = frozenset({"focus", "open"})
#: Steps that act on the looked-at app as a whole, with no ref: a menu
#: path or a key combination. They need a look first, like a ref step.
WHOLE_APP_STEPS = frozenset({"menu", "key_combo"})


@dataclass(frozen=True, slots=True)
class Snapshot:
    app: str
    pid: int
    root: AxNode
    truncated: bool


@dataclass(frozen=True, slots=True)
class ResolvedApp:
    """The installed app an open selector resolved to: ID and shown name."""

    bundle_id: str
    name: str


@dataclass(frozen=True, slots=True)
class Target:
    app: str
    action: str
    node: ViewNode | None
    snapshot: Snapshot | None
    epoch: int
    #: The resolved app's name for an open step, so the approval card
    #: shows the name beside the bundle ID (task 323 round 2).
    name: str | None


@dataclass(frozen=True, slots=True)
class PreparedControl:
    identity: ActionIdentity
    act: Callable[[], None]


def whole_app_identity(app: str, step: Step) -> ActionIdentity:
    """What a menu or key_combo step is approved as: its app and item or keys."""
    if step.action == "menu" and step.path is not None:
        return ActionIdentity(app, "AXMenuItem", " > ".join(step.path), ())
    return ActionIdentity(app, None, step.key, ())


class Driver(Protocol):
    def identify(self, app: str | None) -> str: ...
    def resolve_open(self, app: str) -> ResolvedApp: ...
    def read(self, app: str | None) -> Snapshot: ...
    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl: ...
    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl: ...
    def focus(self, app: str) -> str: ...
    def open(self, app: str, live: Callable[[], bool]) -> str: ...
    def restore_focus(self) -> str | None: ...


class DesktopService:
    def __init__(self, driver: Driver) -> None:
        self._driver = driver
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="desktop")
        self.actions = asyncio.Lock()
        self._snapshot: Snapshot | None = None
        self._view: DesktopView | None = None
        self._refs = RefTable()
        self._issued: set[str] = set()
        self._epoch = 0

    @property
    def epoch(self) -> int:
        return self._epoch

    async def close(self) -> None:
        async with self.actions:
            await asyncio.to_thread(self._worker.shutdown)

    async def _call[T](self, call: Callable[[], T]) -> T:
        return await asyncio.get_running_loop().run_in_executor(self._worker, call)

    def invalidate(self) -> None:
        self._epoch += 1
        self._snapshot = None
        self._view = None
        self._issued.clear()

    async def identify(self, app: str | None) -> str:
        return await self._call(lambda: self._driver.identify(app))

    async def resolve_open(self, app: str) -> ResolvedApp:
        """The app an open step's selector resolves to, launching nothing.

        The permission gate runs on this resolved ID, never on the raw
        selector Launch Services would resolve case-insensitively or by
        name (task 323); the name rides along for the approval card.
        """
        return await self._call(lambda: self._driver.resolve_open(app))

    async def look(self, app: str | None) -> str:
        self.invalidate()
        snapshot = await self._call(lambda: self._driver.read(app))
        view, refs = build_view(snapshot.root, ViewLimits(max_chars=8500), self._refs)
        # Keep the counter forever, but keep only keys visible in this snapshot.
        self._refs = RefTable({n.key: n.ref for n in view.nodes}, refs.next_ref)
        self._snapshot, self._view = snapshot, view
        bounded = "\n(View limited; more elements may exist.)" if snapshot.truncated else ""
        content = render(view)
        self._issued = set(re.findall(r"^\s*\[(a[0-9]+)\]", content, re.MULTILINE))
        content = re.sub(r"</(?=untrusted-desktop)", r"<\\/", content, flags=re.IGNORECASE)
        marker = token_hex(8)
        return (
            f'App: {snapshot.app}\n<untrusted-desktop nonce="{marker}">\n'
            f'{content}{bounded}\n</untrusted-desktop nonce="{marker}">'
        )

    def resolve(self, step: Step) -> Target:
        if step.action in APP_STEPS and step.app is not None:
            return Target(step.app, step.action, None, None, self._epoch, None)
        snapshot, view = self._snapshot, self._view
        if snapshot is None or view is None:
            raise DesktopError("Look at the app before using a desktop reference.")
        if step.action in WHOLE_APP_STEPS:
            name = step.path[-1] if step.path is not None else None
            return Target(snapshot.app, step.action, None, snapshot, self._epoch, name)
        if step.ref not in self._issued:
            raise DesktopError("Look again and use a reference from the latest desktop view.")
        for node in view.nodes:
            if f"a{node.ref}" == step.ref:
                if node.secure() or not node.enabled:
                    raise DesktopError("This desktop control cannot be operated.")
                return Target(snapshot.app, step.action, node, snapshot, self._epoch, None)
        raise DesktopError("Look again and use a reference from the latest desktop view.")

    async def restore_focus(self) -> str | None:
        """Put the owner's app back in front after a focus step; its bundle or None."""
        return await self._call(self._driver.restore_focus)

    async def apply(self, target: Target, step: Step) -> str | None:
        return await self.apply_checked(target, step, None)

    async def apply_checked(
        self, target: Target, step: Step, live: Callable[[], bool] | None
    ) -> str | None:
        """Run one approved step; a focus or open step returns the bundle it brought forward."""

        def still_live() -> bool:
            return live is None or live()

        def require_live() -> None:
            if not still_live():
                raise DesktopError(ACTION_STOPPED)

        if target.epoch != self._epoch:
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        if target.snapshot is not None and target.node is None:
            await self._apply_whole_app(target.snapshot, target.app, step, still_live)
            return None
        if target.snapshot is None or target.node is None:
            self.invalidate()

            def bring_in() -> str:
                require_live()
                if step.action == "open":
                    return self._driver.open(target.app, still_live)
                return self._driver.focus(target.app)

            return await self._call(bring_in)
        snapshot, node = target.snapshot, target.node
        approved = ActionIdentity(target.app, node.role, node.label, ())

        def perform() -> None:
            current = self._driver.prepare(snapshot, node.key, step, still_live)
            if not matches_identity(approved, current.identity):
                raise DesktopError(DESKTOP_TARGET_CHANGED)
            require_live()
            current.act()

        try:
            await self._call(perform)
        except (Exception, asyncio.CancelledError):
            self.invalidate()
            raise
        return None

    async def _apply_whole_app(
        self, snapshot: Snapshot, app: str, step: Step, live: Callable[[], bool]
    ) -> None:
        """Run an approved menu or key_combo step on the looked-at app."""
        approved = whole_app_identity(app, step)

        def perform() -> None:
            current = self._driver.prepare_app(snapshot, step, live)
            if not matches_identity(approved, current.identity):
                raise DesktopError(DESKTOP_TARGET_CHANGED)
            if not live():
                raise DesktopError(ACTION_STOPPED)
            current.act()

        try:
            await self._call(perform)
        except (Exception, asyncio.CancelledError):
            self.invalidate()
            raise
