"""Strict, bounded suggestions; the model cannot choose permissions or a provider."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
)

from maxd.schedules.models import Cron, Prompt, Zone
from maxd.schedules.rules import cron_respects_min_gap
from maxd.schedules.slots import valid_cron


def _one_line(value: str) -> str:
    if len(value.splitlines()) != 1:
        raise ValueError("Use one line.")
    return value


def _cron(value: str) -> str:
    if not valid_cron(value):
        raise ValueError("Use a five-field cron expression.")
    if not cron_respects_min_gap(value):
        raise ValueError("Schedule at least 15 minutes between runs.")
    return " ".join(value.split())


Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=60),
    AfterValidator(_one_line),
]
Reason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(_one_line),
]


def valid_emoji(value: object) -> str | None:
    """Keep only an exact, fully qualified emoji sequence; never repair or guess."""
    if not isinstance(value, str) or not 1 <= len(value) <= 16:
        return None

    # Load Unicode data only when an Ideas payload actually contains a candidate.
    from emoji import EMOJI_DATA, STATUS

    entry: dict[str, object] | None = EMOJI_DATA.get(value)
    return value if entry is not None and entry.get("status") == STATUS["fully_qualified"] else None


class _BaseIdea(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    title: Title
    why: Reason
    prompt: Prompt
    # This decoration is saved separately so older engines can still read ideas.json.
    emoji: Annotated[str | None, BeforeValidator(valid_emoji)] = Field(default=None, exclude=True)


class ChatIdea(_BaseIdea):
    kind: Literal["chat"]


class ScheduleIdea(_BaseIdea):
    kind: Literal["schedule"]
    cron: Annotated[Cron, AfterValidator(_cron)]


IdeaSpec = Annotated[ChatIdea | ScheduleIdea, Field(discriminator="kind")]
_Batch = TypeAdapter(Annotated[list[IdeaSpec], Field(min_length=3, max_length=5)])


def parse_ideas(text: str) -> list[IdeaSpec]:
    """Accept an entire JSON batch or raise without accepting any ideas."""
    return _Batch.validate_json(text, strict=True)


class StoredIdea(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    created_at: datetime
    spec: IdeaSpec
    #: The IANA zone the model was told to write the cron in; accepting the
    #: idea saves its schedule in this zone. Ideas stored before the zone was
    #: kept were asked for UTC crons, so a missing zone reads as UTC.
    timezone: Zone = "Etc/UTC"

    @classmethod
    def new(cls, key: str, now: datetime, spec: IdeaSpec, zone: str) -> "StoredIdea":
        return cls(id=key, created_at=now.astimezone(UTC), spec=spec, timezone=zone)
