"""Approval seam shared by Max tool handlers."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import ToolResult
from maxd.files.review import FileReview
from maxd.memory.diff import LineChange, LineCounts
from maxd.shell.classify import ShellKind, primary_kind
from maxd.step_refused import StepRefusal


@dataclass(frozen=True, slots=True)
class ScheduleFacts:
    """What a schedule card shows (task 326): the whole prompt, when it
    runs, as the stored cron or one-off time with its zone, and how its
    risky actions run."""

    when: str
    approval_mode: str
    prompt: str = field(default="", repr=False)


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
    #: When a calendar or reminder write lands, and which calendar or list it
    #: goes into, both already formatted for the card; None for every other tool.
    when: str | None = None
    place: str | None = None
    #: Where a calendar event happens, as the owner gave it (review-429).
    location: str | None = None
    #: What a whole-file memory write changes, for the card.
    change: LineChange | LineCounts | None = field(default=None, repr=False)
    #: The page was served from a local address though its URL names a public host.
    local_network: bool = False
    #: Labelled text a write will store, for the approval card to show in
    #: full (a goal's title and note, a schedule's prompt): the owner
    #: approves the text itself, so it is never cut. It is not a target
    #: the classifier reads and never enters the summary.
    stored: tuple[tuple[str, str], ...] = field(default=(), repr=False)
    #: What a file change outside the workspace writes: the new text or a
    #: unified diff. The approval record keeps it whole; the card shows it
    #: capped (task 322). It never enters the summary or the run events.
    file_review: FileReview | None = field(default=None, repr=False)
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
    #: The schedule a schedule_create or schedule_delete card is about.
    schedule: ScheduleFacts | None = None
    #: Second desktop control on the same approved operation: (role, label).
    desktop_destination: tuple[str, str] | None = None
    #: The saved login a fill_secret fills (task 359): the entry label,
    #: its username hint and the field ref, for the approval card. The
    #: secret itself never reaches the target.
    fill_entry_label: str | None = None
    fill_username: str | None = None
    fill_field_ref: str | None = None
    fill_kind: str | None = None
    fill_first_for_host: bool = False
    #: A card fill's payment-card facts (task 311): brand + last4 from the
    #: entry metadata, the field's frame host when it differs from the
    #: merchant host, and the amount exactly as the page shows it
    #: (``None`` = not shown; never invented). The number, expiry and CVC
    #: never reach the target.
    fill_card_brand: str | None = None
    fill_card_last4: str | None = None
    fill_frame_host: str | None = None
    fill_amount: str | None = None
    #: The entry ref a card approval binds to (task 311): run + merchant
    #: host + ref (+ amount as shown). Metadata the model already holds.
    fill_entry_ref: str | None = None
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
    #: A tainted desktop card may show only the already-redacted, reviewable text.
    reviewed_text: str | None = field(default=None, repr=False)
    text_was_redacted: bool = False
    menu_path: tuple[str, ...] = field(default=(), repr=False)
    reviewed_menu: str | None = field(default=None, repr=False)

    @classmethod
    def fill_secret(
        cls,
        url: str,
        role: str,
        name: str,
        entry_label: str,
        username: str | None,
        field_ref: str,
        kind: str = "password",
        first_for_host: bool = False,
        card_brand: str | None = None,
        card_last4: str | None = None,
        frame_host: str | None = None,
        amount: str | None = None,
        entry_ref: str | None = None,
    ) -> "ToolTarget":
        """The gate's view of a fill: the field, and the saved entry it fills."""
        return cls(
            url,
            "fill_secret",
            role,
            name,
            fill_entry_label=entry_label,
            fill_username=username,
            fill_field_ref=field_ref,
            fill_kind=kind,
            fill_first_for_host=first_for_host,
            fill_card_brand=card_brand,
            fill_card_last4=card_last4,
            fill_frame_host=frame_host,
            fill_amount=amount,
            fill_entry_ref=entry_ref,
        )

    @property
    def shell_kind(self) -> ShellKind | None:
        """The primary shell kind, for readers that name only one."""
        return primary_kind(self.shell_kinds)


@dataclass(frozen=True, slots=True)
class GateDecision:
    allowed: bool
    reason: str = ""
    live: Callable[[], bool] | None = field(default=None, repr=False, compare=False)
    #: Why this decision refused the step before any card, when it did
    #: (task 387). ``None`` when the refusal is one the resolved card
    #: already accounts for (the owner denied it or did not answer),
    #: when another card is already waiting, or when the run ended.
    step_refusal: StepRefusal | None = None
    #: Why ``live`` last refused, when it refused for a reason that
    #: records an event: a Block or an unreadable policy landing
    #: mid-dispatch, or the owner taking control. ``None`` while the
    #: step may still run and when the run simply ended, so a handler
    #: whose dispatch was stopped can attach the refusal to its result.
    live_refusal: Callable[[], StepRefusal | None] | None = field(
        default=None, repr=False, compare=False
    )

    def refusal(self, fallback: str) -> str | None:
        if not self.allowed:
            return self.reason or fallback
        if self.live is not None and not self.live():
            return "This run has ended. The action was not taken."
        return None

    def refused_result(self, fallback: str) -> ToolResult | None:
        """The refused tool result, carrying the typed refusal, or ``None``.

        The refusal rides on the result, not only on this decision, so
        the registry wrapper that records ``step_refused`` events sees
        every refused result pass (task 387). A step ``live`` refused
        mid-dispatch carries ``live_refusal``'s answer; a run that
        simply ended carries none and records no event.
        """
        text = self.refusal(fallback)
        if text is None:
            return None
        refusal = self.step_refusal
        if refusal is None and self.allowed and self.live_refusal is not None:
            refusal = self.live_refusal()
        return ToolResult(text, True, refusal=refusal)

    def dispatch_refusal(self) -> StepRefusal | None:
        """Why ``live`` stopped this dispatch, for the handler's error result.

        A driver that converts a stopped step into its own error text
        (the desktop and browser drivers do) loses the typed refusal;
        the handler attaches this instead, so a Block or an owner
        take-over mid-dispatch still records its event (task 387). A
        run that simply ended returns ``None``.
        """
        return self.live_refusal() if self.live_refusal is not None else None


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


async def refused_result_off_loop(decision: GateDecision, fallback: str) -> ToolResult | None:
    """``decision.refused_result`` with its database read off the event loop,
    the way :func:`refusal_off_loop` reads ``decision.refusal``."""
    if not decision.allowed or decision.live is None:
        return decision.refused_result(fallback)
    return await asyncio.to_thread(decision.refused_result, fallback)


class Gate(Protocol):
    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision: ...

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        """Whether ``check`` would ask the owner because of the target's risk category."""
        ...
