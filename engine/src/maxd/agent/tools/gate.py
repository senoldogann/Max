"""Approval seam shared by Max tool handlers."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from maxd.agent.run_context import RunContext
from maxd.memory.diff import LineChange, LineCounts
from maxd.shell.classify import ShellKind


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
    #: What a whole-file memory write changes, for the card.
    change: LineChange | LineCounts | None = field(default=None, repr=False)
    #: The page was served from a local address though its URL names a public host.
    local_network: bool = False
    #: A shell command and the folder it runs in, for the card: the owner
    #: approves the command itself, so unlike typed text it is shown.
    #: ``shell_kind`` is its classification and ``tainted`` whether the
    #: conversation carries untrusted text (task 319).
    command: str | None = field(default=None, repr=False)
    cwd: str | None = None
    shell_kind: ShellKind | None = None
    tainted: bool = False


@dataclass(frozen=True, slots=True)
class GateDecision:
    allowed: bool
    reason: str = ""
    live: Callable[[], bool] | None = field(default=None, repr=False, compare=False)

    def refusal(self, fallback: str) -> str | None:
        if not self.allowed:
            return self.reason or fallback
        if self.live is not None and not self.live():
            return "This run has ended. The action was not taken."
        return None


class Gate(Protocol):
    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision: ...

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        """Whether ``check`` would ask the owner because of the target's risk category."""
        ...
