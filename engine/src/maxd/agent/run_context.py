"""Authorization data fixed when a run starts."""

from dataclasses import dataclass

from maxd.schedules.models import ApprovalMode


@dataclass(frozen=True, slots=True)
class RunContext:
    run_id: str
    approval_mode: ApprovalMode
    schedule_id: str | None
