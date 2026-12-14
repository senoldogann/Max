"""The scheduler-wide hold: its request and its answer.

Kept out of ``schedules.models`` so that file stays under the 400-line
ceiling (task 448, review 400 item 4). The hold pauses every schedule at
once, built-in checks included, and survives a restart because it is stored.
"""

from pydantic import AwareDatetime, BaseModel, ConfigDict, StrictBool


class _Model(BaseModel):
    """The same strict shape the other schedule bodies use."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class SchedulerHoldIn(_Model):
    """The hold body: whether every schedule is paused at once."""

    paused: StrictBool


class SchedulerHoldOut(_Model):
    """The scheduler-wide hold, as read and as written back.

    ``updated_at`` is null until the hold is first set, so a fresh store
    reads as not paused instead of as left unchanged by someone.
    """

    paused: StrictBool
    updated_at: AwareDatetime | None
