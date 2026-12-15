"""Validated, named wire models shared by REST and the store."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Literal, LiteralString, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic.config import JsonDict
from pydantic_core import PydanticCustomError

from maxd.model_choice import MAX_MODEL_LENGTH, Effort, valid_model
from maxd.schedules.rules import cron_respects_min_gap
from maxd.schedules.slots import valid_cron

type ReopenGoalStatus = Literal["tracking", "active"]
type GoalStatus = Literal["tracking", "active", "done"]
type ScheduleKind = Literal["cron", "once"]
type ApprovalMode = Literal["full_auto", "ask_risky"]
type ProviderName = Literal["claude-subscription", "claude-api", "opencode-go"]
#: Who created a schedule: the owner (apps, ideas, engine) or the agent's tool.
type ScheduleCreator = Literal["owner", "agent"]


def _one_line(value: str) -> str:
    if len(value.splitlines()) > 1:
        raise ValueError("Use one line.")
    return value


def _model_name(value: str) -> str:
    if not valid_model(value):
        raise ValueError("Use a model name or alias such as sonnet, opus or haiku.")
    return value


Line = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\r\n]+$"),
    AfterValidator(_one_line),
]
Progress = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^[^\r\n]*$")
]
#: Unicode White_Space, the set ``strip_whitespace`` trims (pydantic-core
#: trims with Rust's ``str::trim``). The canonical create spec trims the
#: prompt with exactly this set, not ``str.strip()``, which also strips
#: U+001C..U+001F: the signed prompt is then the stored one. MaxKit
#: trims with the same list (``scheduleSpecWhitespace``).
SPEC_WHITESPACE = (
    "\t\n\v\f\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006"
    "\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
)
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8192)]
Cron = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Zone = Annotated[str, StringConstraints(min_length=1, max_length=100)]
#: A Claude model for one schedule: an alias or a full name, empty for the
#: CLI's own choice. Absent means the settings' model.
ModelName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=MAX_MODEL_LENGTH),
    AfterValidator(_model_name),
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GoalFields(_Model):
    model_config = ConfigDict(title="GoalSpec")

    title: Line
    category: Line
    status: GoalStatus = "tracking"
    progress_note: Progress = ""


class GoalSpec(GoalFields):
    parent_id: Line | None = None


class GoalPatch(_Model):
    title: Line | None = None
    category: Line | None = None
    status: GoalStatus | None = None
    progress_note: Progress | None = None
    parent_id: Line | None = None


class GoalOut(GoalSpec):
    model_config = ConfigDict(title="GoalOut", json_schema_serialization_defaults_required=True)

    previous_status: ReopenGoalStatus | None = None
    id: str
    created_at: AwareDatetime


def _invalid(model: str, field: str, message: LiteralString, value: object) -> ValidationError:
    return ValidationError.from_exception_data(
        model,
        [
            {
                "type": PydanticCustomError("value_error", message),
                "loc": (field,),
                "input": value,
            }
        ],
    )


def _require_date(value: object) -> object:
    if value is not None and not isinstance(value, (str, datetime)):
        raise ValueError("Use an ISO 8601 date and time with a UTC offset.")
    return value


def _server_fills_zone(schema: JsonDict) -> None:
    """Keep ``Etc/UTC`` out of the API schema: in a request the server, not
    this in-process default, picks the zone a body leaves out."""
    _ = schema.pop("default", None)


class ScheduleInput(_Model):
    """The stable fields shared by a create request and a stored schedule."""

    goal_id: Line | None = None
    prompt: Prompt
    kind: ScheduleKind
    cron: Cron | None = None
    run_at: AwareDatetime | None = None
    timezone: Zone = Field(
        default="Etc/UTC",
        description=(
            "The IANA zone the cron runs in and a scheduled run reads the owner's time in. "
            "When a create request omits it, the server fills in the Mac's zone."
        ),
        json_schema_extra=_server_fills_zone,
    )
    needs_desktop: StrictBool = False
    approval_mode: ApprovalMode = "ask_risky"
    provider: ProviderName = "claude-subscription"
    enabled: StrictBool = True

    @field_validator("run_at", mode="before")
    @classmethod
    def require_date(cls, value: object) -> object:
        return _require_date(value)

    @field_validator("run_at")
    @classmethod
    def as_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None

    @field_validator("cron")
    @classmethod
    def validate_cron(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not valid_cron(value):
            raise ValueError("Use a valid five-field cron expression.")
        if not cron_respects_min_gap(value):
            # The type is the wire code the apps localize; the message
            # is the English a developer reads in the 422.
            raise PydanticCustomError(
                "cron_too_frequent",
                "Schedule at least 15 minutes between runs.",
            )
        return " ".join(value.split())

    @field_validator("timezone")
    @classmethod
    def validate_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Use an IANA timezone such as Europe/Istanbul.") from None
        return value

    def require_future_run_at(self, now: datetime) -> None:
        """Refuse a one-off time that is not after ``now`` (the injected clock)."""
        if self.kind == "once" and self.run_at is not None and self.run_at <= now:
            raise _invalid("ScheduleSpec", "run_at", "Pick a time in the future.", self.run_at)

    @model_validator(mode="after")
    def match_kind(self) -> Self:
        if self.kind == "cron":
            if self.cron is None:
                raise _invalid("ScheduleSpec", "cron", "Cron schedules need an expression.", None)
            if self.run_at is not None:
                raise _invalid(
                    "ScheduleSpec", "run_at", "Cron schedules do not use run_at.", self.run_at
                )
        else:
            if self.run_at is None:
                raise _invalid("ScheduleSpec", "run_at", "One-off schedules need a date.", None)
            if self.cron is not None:
                raise _invalid(
                    "ScheduleSpec", "cron", "One-off schedules do not use cron.", self.cron
                )
        return self


class ScheduleSpec(ScheduleInput):
    """The stored schedule, including its optional Claude choices."""

    #: The Claude model and effort this schedule's runs use. Absent follows the
    #: settings; an empty model and ``default`` effort ask the CLI for its own.
    model: ModelName | None = None
    effort: Effort | None = None


class ScheduleClaudeChoice(_Model):
    """Replace both overrides; null follows the engine settings."""

    model: ModelName | None
    effort: Effort | None


class ProofBody(_Model):
    """The proof a loosening PATCH carries; extra fields are refused.

    One shape for every loosening route (``docs/device-proof.md``
    section 3): the client sends only the new value and this object.
    """

    challenge_id: str
    signature: str


def schedule_create_canonical_spec(
    prompt: str, cron: str | None, timezone: str, approval_mode: ApprovalMode
) -> str:
    """The canonical spec a Full Auto create signature binds (task 215).

    Sorted-key JSON with no spaces, UTF-8, of exactly the prompt, the
    cron (null for a one-off), the timezone and the approval mode, so a
    signature captured for one schedule cannot create a different one
    before its challenge is consumed. The prompt is trimmed and the
    cron's whitespace collapsed, matching how ``ScheduleSpec`` stores
    them. MaxKit builds the same string in
    ``scheduleCreateCanonicalSpec``; both sides pin one test vector.
    """
    spec = {
        "approval_mode": approval_mode,
        "cron": " ".join(cron.split()) if cron is not None else None,
        "prompt": prompt.strip(SPEC_WHITESPACE),
        "timezone": timezone,
    }
    return json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def schedule_create_proof_target(
    prompt: str, cron: str | None, timezone: str, approval_mode: ApprovalMode
) -> str:
    """The proof target for creating a schedule: ``schedule:new:<sha256>``.

    The hash is over ``schedule_create_canonical_spec``; the rest of the
    signed bytes stay old ``none``, new ``full_auto``, purpose
    ``schedule_create`` (``docs/device-proof.md`` section 4).
    """
    canonical = schedule_create_canonical_spec(prompt, cron, timezone, approval_mode)
    return f"schedule:new:{hashlib.sha256(canonical.encode()).hexdigest()}"


def schedule_edit_canonical_spec(
    prompt: str,
    kind: ScheduleKind,
    cron: str | None,
    run_at: datetime | None,
    timezone: str,
    approval_mode: ApprovalMode,
) -> str:
    """The canonical spec a Full Auto edit signature binds (task 278).

    Like the create spec, plus the kind and the one-off time, so a
    signature for one edit cannot move the schedule to another time
    before its challenge is consumed. ``run_at`` is whole epoch
    seconds (null for a cron schedule): the client signs the instant
    it picked, and a sub-second shift is not a different schedule.
    MaxKit builds the same string in ``scheduleEditCanonicalSpec``;
    both sides pin one test vector.
    """
    spec = {
        "approval_mode": approval_mode,
        "cron": " ".join(cron.split()) if cron is not None else None,
        "kind": kind,
        "prompt": prompt.strip(SPEC_WHITESPACE),
        "run_at": int(run_at.timestamp()) if run_at is not None else None,
        "timezone": timezone,
    }
    return json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def schedule_edit_proof_target(schedule_id: str, spec: ScheduleSpec) -> str:
    """The proof target for editing a schedule: ``schedule:{id}:<sha256>``.

    The hash is over ``schedule_edit_canonical_spec`` of the merged
    spec the edit would store; the rest of the signed bytes stay old
    mode, new ``full_auto``, purpose ``schedule_edit``
    (``docs/device-proof.md`` section 4). Naming the id keeps a
    captured edit signature from creating or editing another schedule.
    """
    canonical = schedule_edit_canonical_spec(
        spec.prompt, spec.kind, spec.cron, spec.run_at, spec.timezone, spec.approval_mode
    )
    return f"schedule:{schedule_id}:{hashlib.sha256(canonical.encode()).hexdigest()}"


class ScheduleCreate(ScheduleInput):
    """The create body: a Full Auto schedule carries a device proof.

    Creating in ``full_auto`` is a loosening (``docs/device-proof.md``
    section 4): the proof rides beside the spec, never inside the
    stored row, so ``ScheduleOut`` does not carry it back.
    """

    proof: ProofBody | None = None


class SchedulePatch(_Model):
    goal_id: Line | None = None
    prompt: Prompt | None = None
    kind: ScheduleKind | None = None
    cron: Cron | None = None
    run_at: AwareDatetime | None = None
    timezone: Zone | None = None
    needs_desktop: StrictBool | None = None
    approval_mode: ApprovalMode | None = None
    provider: ProviderName | None = None
    enabled: StrictBool | None = None
    proof: ProofBody | None = None

    @field_validator("run_at", mode="before")
    @classmethod
    def require_date(cls, value: object) -> object:
        return _require_date(value)


class ScheduleBlocked(_Model):
    """Why a schedule cannot run, structured so the apps word it themselves."""

    kind: Literal["provider_mismatch"]
    provider: ProviderName
    configured_provider: str


class ScheduleOut(ScheduleSpec):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    id: str
    last_slot: AwareDatetime | None
    created_at: AwareDatetime
    #: Failures in a row since the last success or switch-on. At
    #: ``MAX_CONSECUTIVE_SCHEDULE_FAILURES`` the schedule turns off.
    consecutive_failures: int = Field(default=0, ge=0)
    #: Why this schedule cannot run on the configured provider, computed at
    #: read time by the API; never stored. Null when it can run.
    blocked: ScheduleBlocked | None = None
    #: The schedule's home chat, where every run appends (task 566).
    #: Omitted when null (the home was deleted, or the schedule
    #: predates home chats), so an old client sees no new key; the
    #: ``schedule_home_chat`` version feature gates reading it.
    conversation_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    #: Whether a signed hook secret exists for this schedule, computed
    #: at read time from the Keychain; never stored, and the secret
    #: itself is never on the wire after its one rotation response.
    hook_enabled: bool = False
    #: ``agent`` when the agent's schedule_create made it (task 326).
    created_by: ScheduleCreator = "owner"
    #: The chat the agent created it from; omitted when null.
    source_conversation_id: str | None = Field(default=None, exclude_if=lambda value: value is None)


def schedule_blocked(schedule: ScheduleOut, configured_provider: str) -> ScheduleBlocked | None:
    """Why ``schedule`` cannot run while maxd runs ``configured_provider``.

    Null when the providers match. A blocked schedule is skipped without
    consuming its slot, so when the provider matches again the skipped slot
    runs at the next tick: a one-off schedule runs late rather than never.
    """
    if schedule.provider == configured_provider:
        return None
    return ScheduleBlocked(
        kind="provider_mismatch",
        provider=schedule.provider,
        configured_provider=configured_provider,
    )
