"""Max's pointer rests on a desktop step's target while its card is pending (task 693).

Display only: the pointer never decides anything and takes no click. The
target is the step's resolved accessibility frame, never a model point.
"""

import asyncio
import contextlib
import logging
import math
from collections.abc import Callable
from typing import cast

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, GateDecision, ToolTarget
from maxd.desktop.input import Step
from maxd.desktop.pointer import PointerCommand, PointerOverlay
from maxd.desktop.service_types import Target

_LOG = logging.getLogger(__name__)

_WAITING: dict[str, str] = {
    "en": "waiting for approval",
    "tr": "onay bekliyor",
    "fi": "odottaa hyväksyntää",
}
_POLL_SECONDS = 0.02
#: Gates without a broker (test doubles) are treated as waiting after this long.
_UNKNOWN_PENDING_SECONDS = 0.05


def waiting_label(locale: str) -> str:
    """The pill's words while a card is pending, in the owner's language."""
    language = locale.replace("_", "-").split("-")[0].casefold()
    return f"Max · {_WAITING.get(language, _WAITING['en'])}"


def waiting_command(target: Target, locale: str) -> PointerCommand | None:
    """Rest on the resolved ref's centre without a click; ``None`` when no frame."""
    node = target.node
    frame = node.frame if node is not None else None
    if frame is None:
        return None
    center = frame.center()
    if not all(math.isfinite(value) for value in center):
        return None
    return PointerCommand(
        op="move",
        x=center[0],
        y=center[1],
        click=False,
        label=waiting_label(locale),
    )


def _waiting_broker(gate: object) -> Callable[[str], bool] | None:
    current: object = gate
    for _ in range(4):
        broker = getattr(current, "broker", None)
        waiting = getattr(broker, "waiting", None)
        if callable(waiting):
            return cast(Callable[[str], bool], waiting)
        current = getattr(current, "_gate", None)
        if current is None:
            return None
    return None


async def check_with_approval_pointer(
    pointer: PointerOverlay | None,
    gate: Gate,
    run: RunContext,
    target: Target,
    step: Step,
    approval: ToolTarget,
) -> GateDecision:
    """Run the desktop gate check, resting the pointer at the target while pending."""
    if pointer is None:
        return await gate.check(run, "desktop_act", approval)
    waiting = _waiting_broker(gate)
    loop = asyncio.get_running_loop()
    started = loop.time()
    task = asyncio.create_task(gate.check(run, "desktop_act", approval))
    shown = False
    logged = False
    try:
        while not task.done():
            pending = (
                waiting(run.run_id)
                if waiting is not None
                else loop.time() - started >= _UNKNOWN_PENDING_SECONDS
            )
            if pending and not shown and not logged:
                command = waiting_command(target, pointer.locale)
                if command is None:
                    logged = True
                    _LOG.warning(
                        "desktop_approval_pointer_no_frame",
                        extra={"run_id": run.run_id, "action": step.action},
                    )
                else:
                    await pointer.show(command)
                    shown = True
            await asyncio.wait({task}, timeout=_POLL_SECONDS)
        decision = task.result()
    except asyncio.CancelledError:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        if shown:
            await pointer.rest()
        raise
    except BaseException:
        if shown:
            await pointer.rest()
        raise
    return decision
