"""Executing approved desktop steps and visible-text checks on the worker."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Protocol, runtime_checkable

from maxd.action_identity import DESKTOP_TARGET_CHANGED, ActionIdentity, matches_identity
from maxd.desktop.escape_stop import input_scope
from maxd.desktop.input import OBSERVE_STEPS, Step
from maxd.desktop.types import (
    ACTION_STOPPED,
    DesktopError,
    Driver,
    PreparedControl,
    Snapshot,
    StepOutcome,
    Target,
    whole_app_identity,
)
from maxd.desktop.verify_text import visible_text_matches
from maxd.desktop.view import ViewNode
from maxd.desktop.window_root import focused_window_key


@runtime_checkable
class DragDriver(Protocol):
    def prepare_drag(
        self, snapshot: Snapshot, key: int, destination: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl: ...


class WorkerCall(Protocol):
    def __call__[T](self, call: Callable[[], T], /) -> Awaitable[T]: ...


def checked_snapshot(driver: Driver, snapshot: Snapshot, live: Callable[[], bool]) -> Snapshot:
    if not live():
        raise DesktopError(ACTION_STOPPED)
    fresh = driver.read(snapshot.app)
    window = focused_window_key(snapshot.root)
    if fresh.pid != snapshot.pid or focused_window_key(fresh.root) != window:
        raise DesktopError(DESKTOP_TARGET_CHANGED)
    if not live():
        raise DesktopError(ACTION_STOPPED)
    return fresh


def prepare_control(
    driver: Driver,
    snapshot: Snapshot,
    node: ViewNode,
    destination: ViewNode | None,
    step: Step,
    live: Callable[[], bool],
) -> PreparedControl:
    if destination is None:
        return driver.prepare(snapshot, node.key, step, live)
    if not isinstance(driver, DragDriver):
        raise DesktopError("This desktop does not support a drag between references.")
    return driver.prepare_drag(snapshot, node.key, destination.key, step, live)


@dataclass(frozen=True, slots=True)
class StepRunner:
    call: WorkerCall
    driver: Driver
    invalidate: Callable[[], None]
    clear_expandable: Callable[[], None]

    async def check_expectations(
        self, snapshot: Snapshot, expected: tuple[str, ...], live: Callable[[], bool]
    ) -> None:
        fresh = await self.call(lambda: checked_snapshot(self.driver, snapshot, live))
        if any(visible_text_matches(fresh.root, text) for text in expected):
            raise DesktopError("The expected text was already visible before the batch.")

    async def _observe(self, snapshot: Snapshot, step: Step, live: Callable[[], bool]) -> None:
        if step.action == "wait":
            await asyncio.sleep(step.seconds or 0)
            if not await self.call(live):
                raise DesktopError(ACTION_STOPPED)
            return
        fresh = await self.call(lambda: checked_snapshot(self.driver, snapshot, live))
        if not step.text or not visible_text_matches(fresh.root, step.text):
            raise DesktopError("The expected text was not visible after the action.")

    async def apply(
        self,
        epoch: int,
        target: Target,
        step: Step,
        live: Callable[[], bool] | None,
        *,
        tainted: bool = False,
    ) -> StepOutcome:
        def still_live() -> bool:
            return live is None or live()

        if target.epoch != epoch:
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
            return await self._apply_app(target.app, step, still_live)
        return await self._apply_control(target, snapshot, target.node, step, still_live)

    async def _apply_app(self, app: str, step: Step, live: Callable[[], bool]) -> StepOutcome:
        self.invalidate()

        def bring_in() -> str:
            # Runs on the desktop worker thread: ``live`` re-reads the
            # gate's database and must stay off the event loop.
            if not live():
                raise DesktopError(ACTION_STOPPED)
            with input_scope():
                if step.action == "open":
                    return self.driver.open(app, live)
                return self.driver.focus(app)

        return StepOutcome(focused=await self.call(bring_in))

    async def _apply_control(
        self,
        target: Target,
        snapshot: Snapshot,
        node: ViewNode,
        step: Step,
        live: Callable[[], bool],
    ) -> StepOutcome:
        destination = target.destination
        fields = (destination.role, destination.label) if destination else ()
        approved = ActionIdentity(target.app, node.role, node.label, fields)

        def perform() -> str | None:
            current = prepare_control(self.driver, snapshot, node, destination, step, live)
            if not matches_identity(approved, current.identity):
                raise DesktopError(DESKTOP_TARGET_CHANGED)
            if not live():
                raise DesktopError(ACTION_STOPPED)
            with input_scope():
                return current.act()

        try:
            note = await self.call(perform)
        except (Exception, asyncio.CancelledError):
            self.invalidate()
            raise
        self.clear_expandable()
        return StepOutcome(path_note=note)

    async def _apply_whole_app(
        self, snapshot: Snapshot, app: str, step: Step, live: Callable[[], bool]
    ) -> str | None:
        """Run an approved menu or key_combo step on the looked-at app."""
        approved = whole_app_identity(app, step)

        def perform() -> str | None:
            current = self.driver.prepare_app(snapshot, step, live)
            if not matches_identity(approved, current.identity):
                raise DesktopError(DESKTOP_TARGET_CHANGED)
            if not live():
                raise DesktopError(ACTION_STOPPED)
            with input_scope():
                return current.act()

        try:
            return await self.call(perform)
        except (Exception, asyncio.CancelledError):
            self.invalidate()
            raise
