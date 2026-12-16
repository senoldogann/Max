"""Closed step descriptors and the read-only rollback adapter (task 885).

A failed update with no migration leaves newer run events in the old
engine's store. For a new descriptive code, define a neutral fallback
for both typed playback and the device stream. Preserve the original
token for storage, never for a prompt or diagnostics. Do not apply
this rule to decisions, terminal states or event discriminators.
"""

import re
from dataclasses import dataclass
from typing import Literal

from maxd.json_types import JsonObject, JsonValue

type ToolStepOutcome = Literal["ok", "failed", "denied", "timed_out", "stopped", "unknown"]

#: Why a step did not simply succeed, as closed codes. The gate names the
#: refusals it makes; anything else that ends in a tool error is
#: ``tool_error``, because the result text is the model's to read, not a
#: code to parse back.
type ToolStepReason = Literal[
    "owner_denied",
    "approval_expired",
    "already_asking",
    "policy_blocked",
    "policy_unreadable",
    "hard_denied",
    "unshowable",
    "owner_control",
    "run_ended",
    "cancelled",
    "tool_error",
]
#: A bounded cause for a failed tool call, when the tool can name one.
#: The result text stays the model's; this is only the account and diagnostics.
type ToolStepError = Literal[
    "bot_check",
    "http_error",
    "timeout",
    "target_closed",
    "not_found",
    "unreachable",
    "parse_error",
    "withheld",
    "invalid_query",
    "other",
]

TOOL_STEP_ERRORS: tuple[ToolStepError, ...] = (
    "bot_check",
    "http_error",
    "timeout",
    "target_closed",
    "not_found",
    "unreachable",
    "parse_error",
    "withheld",
    "invalid_query",
    "other",
)

TOOL_STEP_REASONS: tuple[ToolStepReason, ...] = (
    "owner_denied",
    "approval_expired",
    "already_asking",
    "policy_blocked",
    "policy_unreadable",
    "hard_denied",
    "unshowable",
    "owner_control",
    "run_ended",
    "cancelled",
    "tool_error",
)


TOOL_STEP_OUTCOMES: tuple[ToolStepOutcome, ...] = (
    "ok",
    "failed",
    "denied",
    "timed_out",
    "stopped",
    "unknown",
)


@dataclass(frozen=True, slots=True, repr=False)
class UnknownStepCodes:
    """Only unrecognized tokens, retained on replay without rewriting the log."""

    error_code: str | None
    outcome: str | None
    reason: str | None
    kind: str | None = None

    def restore(self, data: JsonObject) -> None:
        if self.error_code is not None:
            data["error_code"] = self.error_code
        if self.outcome is not None:
            data["outcome"] = self.outcome
        if self.reason is not None:
            data["reason"] = self.reason
        if self.kind is not None:
            data["kind"] = self.kind


def future_code(value: JsonValue, known: tuple[str, ...]) -> str | None:
    if value is None or value in known:
        return None  # Required fields still pass through the strict decoder.
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", value):
        raise ValueError("invalid persisted enum token")
    return value


def replay_codes(data: JsonObject) -> tuple[JsonObject, UnknownStepCodes | None]:
    """Adapt only descriptive fields. Never invent a kind or a successful outcome."""
    error = future_code(data.get("error_code"), TOOL_STEP_ERRORS)
    outcome = future_code(data.get("outcome"), TOOL_STEP_OUTCOMES)
    reason = future_code(data.get("reason"), TOOL_STEP_REASONS)
    if error is None and outcome is None and reason is None:
        return data, None
    adapted = data.copy()
    if error is not None:
        adapted["error_code"] = "other"
    if outcome is not None:
        adapted["outcome"] = "unknown"
    if reason is not None:
        adapted["reason"] = None
    return adapted, UnknownStepCodes(error, outcome, reason)
