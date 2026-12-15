"""Approval seam shared by Max tool handlers."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from maxd.agent.run_context import RunContext
from maxd.memory.diff import LineChange, LineCounts
from maxd.shell.classify import ShellKind, primary_kind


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
    #: ``shell_kinds`` is its classification (the union of its segments'
    #: kinds, review-424-r4) and ``tainted`` whether the conversation
    #: carries untrusted text (task 319).
    command: str | None = field(default=None, repr=False)
    cwd: str | None = None
    shell_kinds: frozenset[ShellKind] = frozenset()
    tainted: bool = False
    #: The drop zone an upload was dropped on (task 504): its role and
    #: accessible name, for the card's Control row. Its presence is what
    #: makes the card read "drop" instead of "upload".
    drop_target: str | None = None
    #: Keys a memory_edit forgets. The card names these and their count
    #: only; the removed lines are kept out of the change it shows, so
    #: the forgotten text never lands in approvals.target_json.
    forgotten: tuple[str, ...] = ()
    #: For a browser_upload of files the run downloaded: the origin
    #: each file came from, distinct, in file order. ``None``
    #: is a download whose origin Max does not know (task 398).
    downloaded_from: tuple[str | None, ...] = ()
    #: Apple Mail approval-card fields (task 612, review-522-r2): the
    #: validated arguments, shown whole on the card so the owner approves
    #: exactly what is sent or read, with invisible and bidi characters
    #: visible. Never typed text: the owner approves these words.
    mail_to: tuple[str, ...] = ()
    mail_cc: tuple[str, ...] = ()
    mail_subject: str | None = None
    mail_sender: str | None = None
    mail_body: str | None = None
    mail_reply_to: str | None = None
    mail_reply_all: bool = False
    mail_query: str | None = None
    mail_mailbox: str | None = None
    mail_days: int | None = None
    mail_message_id: str | None = None

    @property
    def shell_kind(self) -> ShellKind | None:
        """The primary shell kind, for readers that name only one."""
        return primary_kind(self.shell_kinds)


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


async def refusal_off_loop(decision: GateDecision, fallback: str) -> str | None:
    """``decision.refusal`` with its database read off the event loop.

    ``live`` re-reads the policy and the run state; on a locked
    database that read waits out the busy timeout, so async handlers
    on the browser and desktop paths read it in a thread (task 397).
    A refused decision reads nothing and answers at once.
    """
    if not decision.allowed or decision.live is None:
        return decision.refusal(fallback)
    return await asyncio.to_thread(decision.refusal, fallback)


class Gate(Protocol):
    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision: ...

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        """Whether ``check`` would ask the owner because of the target's risk category."""
        ...
