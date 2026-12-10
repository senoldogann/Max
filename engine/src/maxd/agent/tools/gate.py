"""Approval seam shared by Max tool handlers."""

from dataclasses import dataclass, field
from typing import Protocol

from maxd.agent.run_context import RunContext


@dataclass(frozen=True, slots=True)
class ToolTarget:
    url: str
    action: str
    role: str | None = None
    name: str | None = None
    app_bundle_id: str | None = None
    key: str | None = None
    text: str | None = field(default=None, repr=False)
    fields: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class GateDecision:
    allowed: bool
    reason: str = ""


class Gate(Protocol):
    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision: ...


class FullAutoGate:
    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(True)
