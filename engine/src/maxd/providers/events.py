"""Run event serialisation: the JSON object form of the typed event stream.

Pure functions, so the store and the SSE adapter share one mapping
between events and JSON. The event types live in ``maxd.providers.base``.
"""

from maxd.approvals.types import (
    ApprovalDetail,
    ApprovalFullTextRow,
    ApprovalRequested,
    ApprovalResolved,
    ApprovalTitleArgs,
    categories_of,
    category_of,
    icon_of,
    resolution_of,
    title_key_of,
)
from maxd.files.arguments import stored_arguments
from maxd.json_types import JsonObject, JsonValue
from maxd.live.help import HelpKind, HelpRequested, HelpResolved, HelpStatus
from maxd.providers.base import (
    Done,
    Error,
    ErrorCode,
    RecoveryStep,
    RunEvent,
    TextDelta,
    ToolCall,
    Usage,
    VaultFill,
)
from maxd.secret_requests.types import SecretRequested, SecretResolved
from maxd.secret_requests.types import kind_of as secret_kind_of
from maxd.secret_requests.types import resolution_of as secret_resolution_of
from maxd.step_refused import (
    ArchivedStepRefused,
    StepRefused,
    replay_step_refused,
    step_refused_to_dict,
)
from maxd.tool_steps import ToolStepEvent, replay_tool_step, tool_step_to_dict


def _vault_fill_dict(event: VaultFill) -> JsonObject:
    """A vault fill as its JSON object form: the length, never the value."""
    return {
        "type": "vault_fill",
        "ref": event.ref,
        "kind": event.kind,
        "host": event.host,
        "field_role": event.field_role,
        "length": event.length,
    }


def _tool_call_dict(call: ToolCall) -> JsonObject:
    data: JsonObject = {"type": "tool_call", "id": call.id, "name": call.name}
    stored = stored_arguments(call.name, call.arguments_json)
    if stored is not None:
        data["arguments_json"] = stored
    if call.agent:
        # A sub-agent's call (task 547); the main agent's calls keep
        # the shape they always had.
        data["agent"] = call.agent
        data["depth"] = call.depth
    return data


def _usage_dict(usage: Usage) -> JsonObject:
    data: JsonObject = {
        "type": "usage",
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
    }
    if usage.agent is not None:
        data["agent"] = usage.agent
        data["depth"] = usage.depth
    for key, value in (
        ("fresh_input_tokens", usage.fresh_input_tokens),
        ("cache_read_tokens", usage.cache_read_tokens),
        ("cache_creation_tokens", usage.cache_creation_tokens),
        ("num_turns", usage.num_turns),
    ):
        if value is not None:
            data[key] = value
    return data


def _approval_requested_dict(event: ApprovalRequested) -> JsonObject:
    title_args = event.title_args
    data: JsonObject = {
        "type": "approval_requested",
        "approval_id": event.approval_id,
        "category": event.category,
        "categories": list(event.categories),
        "summary": event.summary,
        "title_key": event.title_key,
        "title_args": {
            "site": title_args.site,
            "app": title_args.app,
            "control": title_args.control,
            "goal": title_args.goal,
            "file": title_args.file,
            "entry": title_args.entry,
            "username": title_args.username,
        },
        "icon": event.icon,
        "scope_offered": event.scope_offered,
        **({"ask_reason": event.ask_reason} if event.ask_reason else {}),
        "details": [
            {"label": d.label, "value": d.value, "sensitive": d.sensitive, "kind": d.kind}
            for d in event.details
        ],
        "always_allow_site": event.always_allow_site,
    }
    if event.full_text:
        # Only a memory card carries verbatim rows (task 361).
        data["full_text"] = [
            {"label": row.label, "value": row.value, "sensitive": row.sensitive}
            for row in event.full_text
        ]
    return data


def event_to_dict(event: RunEvent) -> JsonObject:
    """Serialise a stream event to its JSON object form."""
    match event:
        case TextDelta(text=text, starts_turn=starts_turn):
            delta: JsonObject = {"type": "text_delta", "text": text}
            if starts_turn:
                delta["starts_turn"] = True
            return delta
        case ToolCall() as call:
            return _tool_call_dict(call)
        case Usage() as usage:
            return _usage_dict(usage)
        case Done():
            return {"type": "done"}
        case VaultFill() as fill:
            return _vault_fill_dict(fill)
        case Error(code=code, message=message, resets_at=resets_at):
            error: JsonObject = {"type": "error", "code": code, "message": message}
            if resets_at is not None:
                error["resets_at"] = resets_at
            return error
        case ApprovalRequested() as requested:
            return _approval_requested_dict(requested)
        case ApprovalResolved(approval_id=key, status=status):
            return {"type": "approval_resolved", "approval_id": key, "status": status}
        case ToolStepEvent() as step:
            return tool_step_to_dict(step)
        case StepRefused() | ArchivedStepRefused() as refused:
            return step_refused_to_dict(refused)
        case RecoveryStep(id=step_id, channel=channel, failed=failed):
            return {"type": "recovery_step", "id": step_id, "channel": channel, "failed": failed}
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
        case HelpRequested(request_id=key, kind=kind):
            # The kind only: no page text ever rides in this event.
            return {"type": "help_requested", "request_id": key, "kind": kind}
        case HelpResolved(request_id=key, status=status):
            return {"type": "help_resolved", "request_id": key, "status": status}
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


def _require_length(data: JsonObject) -> int:
    """A required length field, rejecting a bool, which JSON readers treat as an int."""
    value = data.get("length")
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise ValueError("event field 'length' must be an integer")


def _optional_tokens(data: JsonObject, key: str) -> int | None:
    value = data.get(key)
    if value is None or isinstance(value, int):
        return value
    raise ValueError(f"event field {key!r} must be an integer or null")


def _optional_index(data: JsonObject, key: str) -> int | None:
    """An agent index or depth (task 547): absent, or a non-negative integer."""
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    raise ValueError(f"event field {key!r} must be a non-negative integer")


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
            | "no_progress"
            | "too_late"
            | "owner_hold_expired"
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
            kind = item.get("kind")
            if kind not in ("detail", "command"):
                # Events stored before the kind field: derive it once.
                kind = "command" if label == "Command" or label.startswith("Command ") else "detail"
            rows.append(ApprovalDetail(label, value, item.get("sensitive") is True, kind))
    return tuple(rows)


def _approval_full_text(raw: JsonValue) -> tuple[ApprovalFullTextRow, ...]:
    """Verbatim rows from a stored event (task 361); malformed skipped."""
    if not isinstance(raw, list):
        return ()
    rows: list[ApprovalFullTextRow] = []
    for item in raw[:20]:
        if not isinstance(item, dict):
            continue
        label, value = item.get("label"), item.get("value")
        if isinstance(label, str) and isinstance(value, str):
            rows.append(ApprovalFullTextRow(label, value, item.get("sensitive") is True))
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
        site=arg("site"),
        app=arg("app"),
        control=arg("control"),
        goal=arg("goal"),
        file=arg("file"),
        entry=arg("entry"),
        username=arg("username"),
    )


def _tool_call_from(data: JsonObject) -> ToolCall:
    arguments = data.get("arguments_json")
    if arguments is not None and not isinstance(arguments, str):
        raise ValueError("event field 'arguments_json' must be a string")
    return ToolCall(
        id=_require_string(data, "id"),
        name=_require_string(data, "name"),
        arguments_json=arguments,
        agent=_optional_index(data, "agent") or 0,
        depth=_optional_index(data, "depth") or 0,
    )


def _approval_requested_from(data: JsonObject) -> ApprovalRequested:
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
        full_text=_approval_full_text(data.get("full_text")),
        always_allow_site=offer
        if isinstance(offer := data.get("always_allow_site"), str)
        else None,
        scope_offered=data.get("scope_offered") is True,
        ask_reason="tainted" if data.get("ask_reason") == "tainted" else None,
    )


def _recovery_step_from(data: JsonObject) -> RecoveryStep:
    channel, failed = data.get("channel"), data.get("failed")
    match channel:
        case "web_read" | "web_search" | "browser" | "desktop" | "calendar" if isinstance(
            failed, bool
        ):
            return RecoveryStep(_require_string(data, "id"), channel, failed)
        case _:
            raise ValueError("invalid recovery step")


def _help_kind(data: JsonObject) -> HelpKind:
    match data.get("kind"):
        case "login" | "captcha" | "payment" as kind:
            return kind
        case _:
            raise ValueError("invalid help kind")


def _help_status(data: JsonObject) -> HelpStatus:
    match data.get("status"):
        case "continued" | "stopped" as status:
            return status
        case _:
            raise ValueError("invalid help status")


def _secret_resolved_from(data: JsonObject) -> SecretResolved:
    entry_ref = data.get("entry_ref")
    if entry_ref is not None and not isinstance(entry_ref, str):
        raise ValueError("event field 'entry_ref' must be a string or null")
    return SecretResolved(
        _require_string(data, "request_id"),
        secret_resolution_of(data.get("status")),
        entry_ref,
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
            return _tool_call_from(data)
        case "usage":
            return Usage(
                input_tokens=_optional_tokens(data, "input_tokens"),
                output_tokens=_optional_tokens(data, "output_tokens"),
                agent=_optional_index(data, "agent"),
                depth=_optional_index(data, "depth") or 0,
                fresh_input_tokens=_optional_tokens(data, "fresh_input_tokens"),
                cache_read_tokens=_optional_tokens(data, "cache_read_tokens"),
                cache_creation_tokens=_optional_tokens(data, "cache_creation_tokens"),
                num_turns=_optional_tokens(data, "num_turns"),
            )
        case "done":
            return Done()
        case "vault_fill":
            return VaultFill(
                ref=_require_string(data, "ref"),
                kind=_require_string(data, "kind"),
                host=_require_string(data, "host"),
                field_role=_require_string(data, "field_role"),
                length=_require_length(data),
            )
        case "error":
            return Error(
                code=_require_error_code(data),
                message=_require_string(data, "message"),
                resets_at=_optional_epoch(data, "resets_at"),
            )
        case "approval_requested":
            return _approval_requested_from(data)
        case "approval_resolved":
            return ApprovalResolved(
                _require_string(data, "approval_id"), resolution_of(data.get("status"))
            )
        case "tool_step":
            return replay_tool_step(data)
        case "step_refused":
            return replay_step_refused(data)
        case "recovery_step":
            return _recovery_step_from(data)
        case "secret_requested":
            return SecretRequested(
                _require_string(data, "request_id"),
                _require_string(data, "label"),
                _require_string(data, "reason"),
                _require_string(data, "site"),
                secret_kind_of(data.get("kind")),
            )
        case "help_requested":
            return HelpRequested(_require_string(data, "request_id"), _help_kind(data))
        case "help_resolved":
            return HelpResolved(_require_string(data, "request_id"), _help_status(data))
        case "secret_resolved":
            return _secret_resolved_from(data)
        case _:
            raise ValueError(f"unknown event type {event_type!r}")


__all__ = ["event_from_dict", "event_to_dict"]
