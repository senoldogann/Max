"""Run-scoped binding for a model-only native picture, not a registered tool."""

import asyncio
from collections.abc import Callable, Coroutine
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from maxd.desktop.errors import DesktopError
from maxd.desktop.sight import Picture
from maxd.desktop.types import EXPAND_MAX_AGE_SECONDS, LookBase, Snapshot
from maxd.teardown import finish_teardown


@dataclass(frozen=True, slots=True)
class PictureRequest:
    """The app and epoch that the caller approved, from this run's latest look."""

    run_id: str
    app: str
    epoch: int
    read_text: bool


@runtime_checkable
class PictureDriver(Protocol):
    def model_picture(self, snapshot: Snapshot, *, read_text: bool) -> Picture: ...


def approved_picture_snapshot(
    request: PictureRequest,
    *,
    base: LookBase | None,
    snapshot: Snapshot | None,
    epoch: int,
    now: float,
    allowed: Callable[[], bool],
) -> Snapshot:
    if not allowed():
        raise DesktopError("This Mac picture is no longer approved.")
    if (
        snapshot is None
        or base is None
        or not request.run_id
        or base.run_id != request.run_id
        or base.app != request.app
        or snapshot.app != request.app
        or base.pid != snapshot.pid
        or epoch != request.epoch
        or not 0 <= now - base.taken_at <= EXPAND_MAX_AGE_SECONDS
    ):
        raise DesktopError("Look at this window again before taking a model picture.")
    return snapshot


async def capture_while_hidden(
    hidden: AbstractAsyncContextManager[None],
    work: Callable[[], Coroutine[Any, Any, Picture]],
) -> Picture:
    """A cancelled caller still keeps the pointer hidden until native work stops."""
    async with hidden:
        worker = asyncio.create_task(work())

        async def settle_worker() -> None:
            _ = await worker

        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError as stopped:
            # At this point no private result is returned to the cancelled caller.
            await finish_teardown(settle_worker(), pending=stopped, on_failure=lambda _: None)
            raise
