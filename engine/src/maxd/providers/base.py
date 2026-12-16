"""Provider protocol and the typed run event stream.

A provider streams typed events for a run: text deltas, tool calls, token
usage, a terminal ``done`` event, or a terminal ``error`` event. Error codes
are protocol-level categories (``auth``, ``entitlement``, ``quota``,
``reset``, ``transient``, ``malformed``, ``unavailable``, ``interrupted``,
``timed_out``, ``no_progress``, ``owner_hold_expired``);
provider response bodies are never logged or surfaced, only the code and a
short message.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol
from urllib.parse import urlsplit

from maxd.approvals.types import ApprovalRequested, ApprovalResolved
from maxd.attachments.records import PromptAttachment
from maxd.live.help import HelpRequested, HelpResolved
from maxd.model_choice import ModelChoice
from maxd.secret_requests.types import SecretRequested, SecretResolved
from maxd.step_refused import ArchivedStepRefused, StepRefused
from maxd.tool_steps import ToolStepEvent

ErrorCode = Literal[
    "auth",
    "entitlement",
    "quota",
    "reset",
    "transient",
    "malformed",
    "unavailable",
    "interrupted",
    "timed_out",
    "too_late",
    "no_progress",
    "owner_hold_expired",
]

ERROR_CODES: tuple[str, ...] = (
    "auth",
    "entitlement",
    "quota",
    "reset",
    "transient",
    "malformed",
    "unavailable",
    "interrupted",
    "timed_out",
    "too_late",
    "no_progress",
    "owner_hold_expired",
)


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """One turn of conversation history handed to a provider.

    ``attachments`` holds the files this turn carried: their content for the
    message the run answers, a stub naming each file for an earlier message.
    """

    role: str
    text: str
    attachments: tuple[PromptAttachment, ...] = ()


@dataclass(frozen=True, slots=True)
class ProviderPrompt:
    """What one provider call receives: the conversation and the system prompt.

    ``memory_bases`` is the per-key base of the MEMORY.md snapshot the
    system prompt was built from (None when the prompt carries no memory
    snapshot); the run records it so a memory write checks what the run
    saw, not what the owner may have saved since (task 729). A duplicated
    key's base is None: no single line is what the run saw for it.
    """

    history: list[ChatMessage]
    system: str
    memory_bases: tuple[tuple[str, str | None], ...] | None = None


@dataclass(frozen=True, slots=True)
class TextDelta:
    """A piece of the assistant reply text, optionally starting a later model turn."""

    text: str
    starts_turn: bool = False


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A request from the model to call a tool.

    ``id`` is the provider's call id; the tool result must echo it back.
    ``agent`` says which agent made the call: 0 is the main agent, and
    1, 2, ... are sub-agents in the order they started (task 547);
    ``depth`` is how deeply that agent is nested (0 for the main one).
    ``agent_type`` is the ``subagent_type`` the stream gave that agent, absent for the
    main agent and for a stream that never named it (found in review 529 r2).
    """

    id: str
    name: str
    arguments_json: str | None = None
    agent: int = 0
    depth: int = 0
    agent_type: str | None = None
    #: Clocks from the CLI stream (task 690); never persisted on the call.
    model_gap_ms: int | None = None
    ttft_ms: int | None = None


RecoveryChannel = Literal["web_read", "web_search", "browser", "desktop", "calendar"]


@dataclass(frozen=True, slots=True)
class RecoveryStep:
    """A redacted outcome for a route used in a recovery sequence."""

    id: str
    channel: RecoveryChannel
    failed: bool


@dataclass(frozen=True, slots=True)
class ToolResult:
    """The result a tool call got back, echoed by the provider.

    Internal to the engine: run execution folds it into the assistant
    message's tool digest (task 338) and it is never persisted as a run
    event or sent to the apps, so it stays out of ``StreamEvent``.
    ``id`` is the ``ToolCall`` id it answers.
    """

    id: str
    text: str
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class Usage:
    """Token usage; either count may be unknown.

    Without ``agent`` it is the run's usage so far, every agent counted.
    With ``agent`` (1, 2, ... by start order, task 547) it is what that one
    sub-agent used, reported once when it hands back; the run's total that
    follows already includes it, so a reader never adds the two.
    """

    input_tokens: int | None = None
    output_tokens: int | None = None
    agent: int | None = None
    depth: int = 0
    #: Fresh input tokens, kept apart from cache reads and cache writes.
    fresh_input_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    num_turns: int | None = None


@dataclass(frozen=True, slots=True)
class Done:
    """The run finished successfully; no more events follow."""

    ttft_ms: int | None = None


@dataclass(frozen=True, slots=True)
class VaultFill:
    """A saved password was filled into a field (task 310).

    The trail records that a secret was filled and its length; the
    value itself never appears here, in a log line, or in a tool
    result. The apps skip event types they do not know, so this
    trail-only event needs no app change.
    """

    ref: str
    kind: str
    host: str
    field_role: str
    length: int


@dataclass(frozen=True, slots=True)
class Error:
    """The run failed; no more events follow.

    ``resets_at`` is the epoch second the provider's usage window resets,
    when the provider said so; only a ``quota`` error carries one. The
    apps word the reset time in the owner's language and time zone from
    this field, never by parsing the English message.
    """

    code: ErrorCode
    message: str
    resets_at: int | None = None


StreamEvent = TextDelta | ToolCall | RecoveryStep | Usage | Done | Error
#: Everything a provider yields: the run events the apps see, plus the
#: internal ``ToolResult`` only run execution consumes.
ProviderEvent = StreamEvent | ToolResult
RunEvent = (
    StreamEvent
    | ApprovalRequested
    | ApprovalResolved
    | VaultFill
    | ToolStepEvent
    | StepRefused
    | ArchivedStepRefused
    | SecretRequested
    | SecretResolved
    | HelpRequested
    | HelpResolved
)


@dataclass(frozen=True, slots=True)
class McpConnection:
    """One run's tool access: Max's loopback MCP endpoint and its run token.

    Web search is one of Max's own tools behind that endpoint (task 351); the
    provider's own search is never offered. The memory tidy endpoint does not
    serve it, so a tidy run can never send memory text to a search engine.

    ``sub_agents`` says whether the run may also start the provider's own
    sub-agents (task 547). Chat, scheduled, hook and resume runs may; the memory
    tidy run and a skill run may not.
    """

    url: str
    token: str = field(repr=False)
    private_diagnostics: bool = False
    sub_agents: bool = False

    def __post_init__(self) -> None:
        parsed = urlsplit(self.url)
        if (
            parsed.scheme != "http"
            or parsed.hostname != "127.0.0.1"
            or parsed.username is not None
            or parsed.password is not None
            or not self.token
        ):
            raise ValueError("Max MCP requires a loopback URL and a private token")


class Provider(Protocol):
    """A model provider that streams typed run events.

    ``stream`` returns an async iterator (typically an async generator
    function); callers consume it with ``async for``.
    """

    def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        """Stream events for a run over the conversation history.

        ``system_prompt`` is built fresh for every run (base prompt plus the
        owner's IDENTITY.md, SOUL.md and MEMORY.md), so it travels per call, not per
        provider. A local MCP connection, when present, belongs only to that run.
        ``choice`` is the model and effort the owner asked for; a provider
        that cannot pick its model ignores it and never substitutes one.
        """
        ...
