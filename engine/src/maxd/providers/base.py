"""Provider protocol and the typed run event stream.

A provider streams typed events for a run: text deltas, tool calls, token
usage, a terminal ``done`` event, or a terminal ``error`` event. Error codes
are protocol-level categories (``auth``, ``entitlement``, ``quota``,
``reset``, ``transient``, ``malformed``, ``unavailable``, ``interrupted``,
``timed_out``);
provider response bodies are never logged or surfaced, only the code and a
short message.

Event serialisation lives here too, as pure functions, so the store and the
SSE adapter share one mapping between events and JSON.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol
from urllib.parse import urlsplit

from maxd.approvals.types import (
    ApprovalDetail,
    ApprovalRequested,
    ApprovalResolved,
    ApprovalTitleArgs,
    categories_of,
    category_of,
    icon_of,
    resolution_of,
    title_key_of,
)
from maxd.attachments.records import PromptAttachment
from maxd.json_types import JsonObject, JsonValue
from maxd.model_choice import ModelChoice
from maxd.secret_requests.types import (
    SecretRequested,
    SecretResolved,
)
from maxd.secret_requests.types import (
    kind_of as secret_kind_of,
)
from maxd.secret_requests.types import resolution_of as secret_resolution_of
from maxd.tool_steps import ToolStepEvent, tool_step_from_dict, tool_step_to_dict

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
    """What one provider call receives: the conversation and the system prompt."""

    history: list[ChatMessage]
    system: str


@dataclass(frozen=True, slots=True)
class TextDelta:
    """A piece of the assistant reply text, optionally starting a later model turn."""

    text: str
    starts_turn: bool = False


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A request from the model to call a tool.

    ``id`` is the provider's call id; the tool result must echo it back.
    """

    id: str
    name: str
    arguments_json: str | None = None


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
    """Token usage for the run so far; either count may be unknown."""

    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class Done:
    """The run finished successfully; no more events follow."""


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
    | ToolStepEvent
    | SecretRequested
    | SecretResolved
)


@dataclass(frozen=True, slots=True)
class McpConnection:
    """One run's tool access: Max's loopback MCP endpoint and its run token.

    ``web_search`` says whether the run may also search the web with the
    provider's own search tool. Chat and scheduled runs may; the memory tidy
    run may not, so it can never send memory text to a search engine.
    """

    url: str
    token: str = field(repr=False)
    web_search: bool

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
        owner's SOUL.md and MEMORY.md), so it travels per call, not per
        provider. A local MCP connection, when present, belongs only to that run.
        ``choice`` is the model and effort the owner asked for; a provider
        that cannot pick its model ignores it and never substitutes one.
        """
        ...


def event_to_dict(event: RunEvent) -> JsonObject:
    """Serialise a stream event to its JSON object form."""
    match event:
        case TextDelta(text=text, starts_turn=starts_turn):
            delta: JsonObject = {"type": "text_delta", "text": text}
            if starts_turn:
                delta["starts_turn"] = True
            return delta
        case ToolCall(id=call_id, name=name, arguments_json=arguments_json):
            data: JsonObject = {"type": "tool_call", "id": call_id, "name": name}
            if arguments_json is not None:
                data["arguments_json"] = arguments_json
            return data
        case RecoveryStep(id=step_id, channel=channel, failed=failed):
            return {"type": "recovery_step", "id": step_id, "channel": channel, "failed": failed}
        case Usage(input_tokens=input_tokens, output_tokens=output_tokens):
            return {
                "type": "usage",
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            }
        case Done():
            return {"type": "done"}
        case Error(code=code, message=message, resets_at=resets_at):
            error: JsonObject = {"type": "error", "code": code, "message": message}
            if resets_at is not None:
                error["resets_at"] = resets_at
            return error
        case ApprovalRequested(
            approval_id=key,
            category=category,
            summary=summary,
            categories=categories,
            title_key=title_key,
            title_args=title_args,
            icon=icon,
            details=details,
        ):
            return {
                "type": "approval_requested",
                "approval_id": key,
                "category": category,
                "categories": list(categories),
                "summary": summary,
                "title_key": title_key,
                "title_args": {
                    "site": title_args.site,
                    "app": title_args.app,
                    "control": title_args.control,
                    "goal": title_args.goal,
                    "file": title_args.file,
                },
                "icon": icon,
                "details": [
                    {"label": d.label, "value": d.value, "sensitive": d.sensitive} for d in details
                ],
            }
        case ApprovalResolved(approval_id=key, status=status):
            return {"type": "approval_resolved", "approval_id": key, "status": status}
        case ToolStepEvent() as step:
            return tool_step_to_dict(step)
        case SecretRequested(request_id=key, label=label, reason=reason, site=site, kind=kind):
            # The card's copy only; the value the owner types is never
            # in an event, stored or streamed.
            return {
                "type": "secret_requested",
                "request_id": key,
                "label": label,
                "reason": reason,
                "site": site,
                "kind": kind,
            }
        case SecretResolved(request_id=key, status=status, entry_ref=entry_ref):
            return {
                "type": "secret_resolved",
                "request_id": key,
                "status": status,
                "entry_ref": entry_ref,
            }


def _require_string(data: JsonObject, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise ValueError(f"event field {key!r} must be a string")
    return value


def _optional_tokens(data: JsonObject, key: str) -> int | None:
    value = data.get(key)
    if value is None or isinstance(value, int):
        return value
    raise ValueError(f"event field {key!r} must be an integer or null")


def _optional_epoch(data: JsonObject, key: str) -> int | None:
    """An epoch-second field, rejecting a bool, which JSON readers treat as an int."""
    value = data.get(key)
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return value
    raise ValueError(f"event field {key!r} must be an integer or null")


def _require_error_code(data: JsonObject) -> ErrorCode:
    """Narrow the stored error code to its literal, rejecting unknowns."""
    code: JsonValue = data.get("code")
    match code:
        case (
            "auth"
            | "entitlement"
            | "quota"
            | "reset"
            | "transient"
            | "malformed"
            | "unavailable"
            | "interrupted"
            | "timed_out"
        ):
            return code
        case _:
            raise ValueError(f"unknown error code {code!r}")


def _approval_details(raw: JsonValue) -> tuple[ApprovalDetail, ...]:
    if not isinstance(raw, list):
        return ()
    rows: list[ApprovalDetail] = []
    for item in raw[:20]:
        if not isinstance(item, dict):
            continue
        label, value = item.get("label"), item.get("value")
        if isinstance(label, str) and isinstance(value, str):
            rows.append(ApprovalDetail(label, value, item.get("sensitive") is True))
    return tuple(rows)


def _approval_title_args(raw: JsonValue) -> ApprovalTitleArgs:
    """Typed title arguments from a stored event. An event stored before
    title kinds existed has none and reads as unnamed, so the apps word
    the generic title instead of an old engine sentence."""
    if not isinstance(raw, dict):
        return ApprovalTitleArgs()

    def arg(key: str) -> str:
        value = raw.get(key)
        return value if isinstance(value, str) else ""

    return ApprovalTitleArgs(
        site=arg("site"), app=arg("app"), control=arg("control"), goal=arg("goal"), file=arg("file")
    )


def event_from_dict(data: JsonObject) -> RunEvent:
    """Parse a stream event from its JSON object form.

    Raises ``ValueError`` for unknown types and malformed fields.
    """
    event_type = data.get("type")
    match event_type:
        case "text_delta":
            return TextDelta(_require_string(data, "text"), data.get("starts_turn") is True)
        case "tool_call":
            arguments = data.get("arguments_json")
            if arguments is not None and not isinstance(arguments, str):
                raise ValueError("event field 'arguments_json' must be a string")
            return ToolCall(
                id=_require_string(data, "id"),
                name=_require_string(data, "name"),
                arguments_json=arguments,
            )
        case "recovery_step":
            channel, failed = data.get("channel"), data.get("failed")
            match channel:
                case "web_read" | "web_search" | "browser" | "desktop" | "calendar" if isinstance(
                    failed, bool
                ):
                    return RecoveryStep(_require_string(data, "id"), channel, failed)
                case _:
                    raise ValueError("invalid recovery step")
        case "usage":
            return Usage(
                input_tokens=_optional_tokens(data, "input_tokens"),
                output_tokens=_optional_tokens(data, "output_tokens"),
            )
        case "done":
            return Done()
        case "error":
            return Error(
                code=_require_error_code(data),
                message=_require_string(data, "message"),
                resets_at=_optional_epoch(data, "resets_at"),
            )
        case "approval_requested":
            category = category_of(data.get("category"))
            return ApprovalRequested(
                _require_string(data, "approval_id"),
                category,
                _require_string(data, "summary"),
                # Events stored before the set existed adapt on read to
                # their one category; the log is never rewritten.
                categories=categories_of(data.get("categories"), category),
                title_key=title_key_of(data.get("title_key")),
                title_args=_approval_title_args(data.get("title_args")),
                icon=icon_of(data.get("icon")),
                details=_approval_details(data.get("details")),
            )
        case "approval_resolved":
            return ApprovalResolved(
                _require_string(data, "approval_id"), resolution_of(data.get("status"))
            )
        case "tool_step":
            return tool_step_from_dict(data)
        case "secret_requested":
            return SecretRequested(
                _require_string(data, "request_id"),
                _require_string(data, "label"),
                _require_string(data, "reason"),
                _require_string(data, "site"),
                secret_kind_of(data.get("kind")),
            )
        case "secret_resolved":
            entry_ref = data.get("entry_ref")
            if entry_ref is not None and not isinstance(entry_ref, str):
                raise ValueError("event field 'entry_ref' must be a string or null")
            return SecretResolved(
                _require_string(data, "request_id"),
                secret_resolution_of(data.get("status")),
                entry_ref,
            )
        case _:
            raise ValueError(f"unknown event type {event_type!r}")
