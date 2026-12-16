"""The sink's line kinds, one frozen dataclass each (task 366, format 1).

Every field is a closed token, a number or the engine's own type; no field is
plain ``str`` and none is free text. The writer adds ``at`` and ``kind`` to
every line, so a line kind does not carry them here.

``code`` is the provider layer's ``ErrorCode`` or, on a tool step, its closed
``ToolStepError`` cause; ``category`` is the gate's ``ApprovalCategory``: the
sink takes the engine's types rather than writing them again, so a new value
reaches the sink as a type error.
"""

from dataclasses import dataclass
from typing import Literal

from maxd.approvals.types import ApprovalCategory, ApprovalResolution
from maxd.providers.base import ErrorCode
from maxd.tool_steps import ToolStepError

type RunID = str
"""One run's id, as the engine writes it."""
type RequestID = str
"""One request's id: the app's own ``X-Max-Request-Id``, a 36-character UUID."""
type RouteTemplate = str
"""A route's template from the app's route table, or ``<other>``."""
type ToolName = str
"""A name from the engine's tool registry, or ``external``."""
type ProviderName = str
"""The provider that ran the call."""
type ModelName = str
"""A name from the sink's closed model list, or ``custom``."""

type AdmitOutcome = Literal["created", "replayed", "queued"]
"""How an admitted message resolved to a run."""
type RequestMethod = Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
"""The HTTP methods the engine answers."""
type GateOutcome = Literal["allowed", "asked", "refused", "never_ask"]
"""What one approval check decided; ``never_ask`` is an allow only the
mode gave (task 830), never the owner's."""
type StepOutcome = Literal["ok", "error"]
"""How one tool call ended."""
type GateReason = Literal[
    "owner",
    "block",
    "expired",
    "policy_unreadable",
    "ended",
    "hard_deny",
    "already_asking",
    "unshowable",
]
"""Why the gate refused: the owner said no, a Block, a card that expired, an
unreadable policy, a run that ended, a denial no policy can relax, or another
card already waiting for the same run (task 424)."""
type FinalStatus = Literal["finished", "failed", "cancelled", "timed_out"]
"""Every end state a run has; a new one is a type error here."""


@dataclass(frozen=True, slots=True)
class RunAdmitted:
    """One request that admitted a message, and the run it resolved to.

    One line per request, written where the message is admitted; a queued
    send and a replayed send therefore carry their own request id.
    """

    request_id: RequestID
    run_id: RunID
    outcome: AdmitOutcome


@dataclass(frozen=True, slots=True)
class RequestAnswered:
    """One answered request, by its route template rather than its raw path."""

    request_id: RequestID
    method: RequestMethod
    route: RouteTemplate
    status: int
    duration_ms: float
    code: ErrorCode | None


@dataclass(frozen=True, slots=True)
class ProviderCall:
    """One call to the model provider, written by the caller that has the run.

    ``code`` is how the provider's stream ended, and ``None`` means it ended
    with a reply. A text job's checks that run while the stream is open (a
    tool call, a reply that is too long) are ``malformed`` here; a reply that
    the job rejects or cannot save at its commit is reported on
    ``run_finalized`` only.
    """

    run_id: RunID
    provider: ProviderName
    model: ModelName
    duration_ms: float
    status: int | None
    code: ErrorCode | None
    tokens_in: int | None
    tokens_out: int | None
    ttft_ms: int | None = None
    prompt_chars: int | None = None
    history_chars: int | None = None
    prompt_version: int | None = None
    cache_read: int | None = None
    cache_creation: int | None = None
    num_turns: int | None = None
    model_gap_ms: int | None = None


@dataclass(frozen=True, slots=True)
class ToolStep:
    """One tool call a run made, with its outcome."""

    run_id: RunID
    tool: ToolName
    outcome: StepOutcome
    duration_ms: float
    code: ErrorCode | ToolStepError | None
    model_gap_ms: int | None = None
    ttft_ms: int | None = None


@dataclass(frozen=True, slots=True)
class GateDecision:
    """One approval decision, joined to its request when a device made it."""

    run_id: RunID
    request_id: RequestID | None
    tool: ToolName
    decision: GateOutcome
    category: ApprovalCategory | None
    """The category the decision was made under; ``None`` for a tool that has none."""
    resolution: ApprovalResolution | None
    """The broker's answer when a card was shown; ``None`` when none was."""
    reason: GateReason | None
    """Why the gate refused; ``None`` when it allowed the step."""


@dataclass(frozen=True, slots=True)
class RunFinalized:
    """One run's end: its state, how long it took and why it ended."""

    run_id: RunID
    status: FinalStatus
    duration_ms: float
    """From admission to the terminal write: it includes the time a message
    waited in the queue and, for a run ended by recovery, the time the engine
    was down; ``provider_call.duration_ms`` is the execution time."""
    code: ErrorCode | None


type DiagnosticsLine = (
    RunAdmitted | RequestAnswered | ProviderCall | ToolStep | GateDecision | RunFinalized
)
"""Every line the sink accepts, as one union: anything else is a type error."""

LINES: tuple[type[DiagnosticsLine], ...] = (
    RunAdmitted,
    RequestAnswered,
    ProviderCall,
    ToolStep,
    GateDecision,
    RunFinalized,
)
"""Every line kind the sink accepts."""
