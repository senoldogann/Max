"""Validated, named wire models shared by REST and the store."""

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

from maxd.schedules.slots import valid_cron

type GoalStatus = Literal["tracking", "active", "done"]
type ScheduleKind = Literal["cron", "once"]
type ApprovalMode = Literal["full_auto", "ask_risky"]
type ProviderName = Literal["claude-subscription", "claude-api", "opencode-go"]


def _one_line(value: str) -> str:
    if len(value.splitlines()) > 1:
        raise ValueError("Use one line.")
    return value


Line = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\r\n]+$"),
    AfterValidator(_one_line),
]
Progress = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^[^\r\n]*$")
]
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8192)]
Cron = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Zone = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GoalSpec(_Model):
    title: Line
    category: Line
    status: GoalStatus = "tracking"
    progress_note: Progress = ""


class GoalPatch(_Model):
    title: Line | None = None
    category: Line | None = None
    status: GoalStatus | None = None
    progress_note: Progress | None = None


class GoalOut(GoalSpec):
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


class ScheduleSpec(_Model):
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


class ProofBody(_Model):
    """The proof a loosening PATCH carries; extra fields are refused.

    One shape for every loosening route (``docs/device-proof.md``
    section 3): the client sends only the new value and this object.
    """

    challenge_id: str
    signature: str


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
    id: str
    last_slot: AwareDatetime | None
    created_at: AwareDatetime
    #: Why this schedule cannot run on the configured provider, computed at
    #: read time by the API; never stored. Null when it can run.
    blocked: ScheduleBlocked | None = None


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
