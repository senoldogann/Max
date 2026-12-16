"""desktop_point guide mode (task 692): when the owner asks where
something is, Max points instead of clicking. A ref from this run's
latest desktop_look/desktop_search (never coordinates) is circled or
boxed under a short label by the existing pointer helper; no input is
posted, the gate is a look's (observe), and a stale ref is refused as
an act's. Original Max code; no Freefall code was adapted.
"""

import logging
import math
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.action_identity import DESKTOP_TARGET_CHANGED
from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget, refused_result_off_loop
from maxd.agent.tools.registry import Handler, JsonObject, ToolResult, ToolSpec
from maxd.desktop.pointer import guide_command
from maxd.desktop.service import DesktopError, DesktopRefusal, DesktopService

_LOG = logging.getLogger(__name__)


class _Point(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ref: str = Field(pattern=r"^a[1-9][0-9]{0,15}$")
    style: Literal["point", "highlight"] = "point"
    label: str = Field(default="", max_length=60)


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def desktop_point_entry(desktop: DesktopService, gate: Gate) -> tuple[ToolSpec, Handler]:
    spec = _spec(
        "desktop_point",
        "Show the owner where an element is on the Mac screen instead of clicking "
        "it: use when the owner asks where something is or to be shown it. Takes a "
        "ref from the latest desktop_look or desktop_search; style point circles "
        "it, highlight boxes it, label (at most 60 characters) shows beside it "
        "for a few seconds. Nothing is clicked or typed.",
        _Point,
    )
    return spec, DesktopPoint(desktop, gate).point


class DesktopPoint:
    def __init__(self, desktop: DesktopService, gate: Gate) -> None:
        self._desktop = desktop
        self._gate = gate

    async def point(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = _Point.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "Give a ref from the latest desktop_look or desktop_search, "
                "style point or highlight, and a label of at most 60 characters.",
                True,
            )
        try:
            async with self._desktop.actions:
                target = self._desktop.point_target(request.ref, run.run_id)
                epoch = self._desktop.epoch
            pointer = self._desktop.pointer
            if pointer is None or not pointer.enabled:
                return ToolResult("The on-screen pointer is not available here.", True)
            decision = await self._gate.check(
                run, "desktop_point", ToolTarget("", "look", app_bundle_id=target.app)
            )
            if denied := await refused_result_off_loop(
                decision, "Desktop access was not approved."
            ):
                return denied
            async with self._desktop.actions:
                if self._desktop.epoch != epoch:
                    return ToolResult(DESKTOP_TARGET_CHANGED, True)
                target = self._desktop.point_target(request.ref, run.run_id)
                if denied := await refused_result_off_loop(
                    decision, "Desktop access was not approved."
                ):
                    return denied
                frame = target.node.frame if target.node is not None else None
                if frame is None or not all(
                    math.isfinite(value) for value in (frame.x, frame.y, frame.width, frame.height)
                ):
                    return ToolResult(
                        "That element has no place on screen to point at. Look again.", True
                    )
                await pointer.show(
                    guide_command(
                        (frame.x, frame.y, frame.width, frame.height),
                        request.style,
                        request.label,
                    )
                )
            return ToolResult(
                "Shown on the owner's screen for a few seconds; nothing was clicked or typed.",
                False,
            )
        except DesktopRefusal as error:
            return ToolResult(str(error), True, refusal=error.refusal)
        except DesktopError as error:
            return ToolResult(str(error), True)
        except Exception as error:
            _LOG.warning(
                "desktop_tool_failed",
                extra={"tool": "desktop_point", "error": type(error).__name__},
            )
            return ToolResult("The element could not be pointed at.", True)
