"""Approval seam shared by Max tool handlers."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class GateTarget:
    url: str
    action: str
    role: str | None = None
    name: str | None = None


@dataclass(frozen=True, slots=True)
class GateDecision:
    allowed: bool
    reason: str = ""


class Gate(Protocol):
    async def check(self, tool: str, target: GateTarget) -> GateDecision: ...


class FullAutoGate:
    async def check(self, tool: str, target: GateTarget) -> GateDecision:
        return GateDecision(True)
