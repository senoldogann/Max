"""The memory tools' refusals that carry a step record (task 387).

Split out of ``memory`` so that file stays under the size rule
(recheck-386-r2).
"""

from maxd.agent.tools.memory_edit import SCHEDULED_REFUSAL
from maxd.agent.tools.registry import ToolResult
from maxd.approvals.types import ApprovalCategory, ApprovalTitleArgs
from maxd.step_refused import StepRefusal

SOUL_TOO_LARGE = (
    "This SOUL.md change is too large for the owner to see in full on the approval "
    "card, so nothing was written. Make one small SOUL.md change per memory_write: "
    "add, edit or remove one short line, then write the next change."
)


def scheduled_result(tool: str) -> ToolResult:
    """A scheduled run's memory write, refused before any card.

    The engine hard-refuses every memory write tool in a scheduled run,
    so the step records as ``hard_denied`` under the name its card would
    have carried.
    """
    file = "SOUL.md" if tool == "memory_write" else "MEMORY.md"
    categories: tuple[ApprovalCategory, ...] = (
        ("memory", "system_settings") if tool == "memory_write" else ("memory",)
    )
    return ToolResult(
        SCHEDULED_REFUSAL,
        True,
        refusal=StepRefusal(
            "hard_denied",
            categories,
            "memory_append" if tool == "memory_append" else "memory_edit",
            ApprovalTitleArgs(file=file),
        ),
    )


def soul_too_large_result() -> ToolResult:
    """Too large to show in full on the card: refused before any card, and
    recorded as unshowable."""
    return ToolResult(
        SOUL_TOO_LARGE,
        True,
        refusal=StepRefusal(
            "unshowable",
            ("memory", "system_settings"),
            "memory_edit",
            ApprovalTitleArgs(file="SOUL.md"),
        ),
    )
