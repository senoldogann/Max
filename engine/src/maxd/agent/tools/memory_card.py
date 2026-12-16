"""Which whole-file memory writes are refused before the approval card, and why.

Pure (task 319 round 4). A conversation that read no outside content
keeps the rule memory had before taint existed: an IDENTITY.md or SOUL.md
change must fit the card (``change_misfit``), a MEMORY.md write is not checked. A
tainted conversation checks both files with ``tainted_change_misfit``.
Each refusal names its reason and what the model can write instead.
The untainted comparison collapses whitespace, so it has no whitespace
refusal.

A refused write carries its typed ``StepRefusal`` (task 387), named the
way its card would have been: a card-fit refusal is ``unshowable``, a
scheduled run's write is ``hard_denied``.
"""

from maxd.agent.tools.memory_edit import SCHEDULED_REFUSAL, parse_write
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.approvals.card_fit import (
    CardMisfit,
    CollapsedMisfit,
    change_misfit,
    tainted_change_misfit,
)
from maxd.approvals.full_text import FULL_TEXT_LIMIT, full_text_value
from maxd.approvals.types import ApprovalCategory, ApprovalTitleArgs, ApprovalTitleKey
from maxd.memory import MemoryFile
from maxd.memory.diff import LineChange, LineCounts
from maxd.step_refused import RefusalReason, StepRefusal

#: The file name each whole-file ``memory_write`` target carries on its card.
WRITE_NAMES: dict[str, str] = {"identity": "IDENTITY.md", "soul": "SOUL.md"}

_STANDING_REFUSALS: dict[CollapsedMisfit, str] = {
    "size": (
        "This {name} change is too large for the owner to see in full on the "
        "approval card, so nothing was written. Make one small {name} change per "
        "memory_write: add, edit or remove one short line, then write the next change."
    ),
    "hidden": (
        "This {name} change adds a hidden or control character that the approval "
        "card cannot show, such as a zero-width character or an emoji variation "
        "selector, so nothing was written. Write the line without it."
    ),
}

_TAINTED_PREFIX = (
    "This conversation has read outside content, so the owner must be able to "
    "read the whole change on the approval card before it is saved. Nothing was saved. "
)
_TAINTED_ADVICE = " Or tell the owner to ask for this in a new conversation."
_TAINTED_REFUSALS: dict[CardMisfit, str] = {
    "size": (
        "This change is longer than the card shows: at most 280 characters of "
        "added lines and 280 of removed lines. Make a smaller change per "
        "memory_write."
    ),
    "hidden": (
        "This change adds a line with a hidden or control character that the card "
        "cannot show, such as a zero-width character or an emoji variation "
        "selector. Write the line without it."
    ),
    "whitespace": (
        "This change adds whitespace that the card cannot show: a tab, a run of "
        "spaces, a space at either end of a line, a line of only whitespace, or a "
        "line break other than a newline. Write each added line with single spaces "
        "between words and nothing at either end, and add no whitespace-only lines."
    ),
}


def tainted_write_refusal(before: str, after: str, change: LineChange | LineCounts) -> str | None:
    """The refusal for a tainted memory_write the card cannot show whole, or None."""
    misfit = tainted_change_misfit(before, after, change)
    if misfit is None:
        return None
    return _TAINTED_PREFIX + _TAINTED_REFUSALS[misfit] + _TAINTED_ADVICE


def full_text_refusal(change: LineChange | LineCounts) -> str | None:
    """Refusal when added/removed lines pass the full-text bound (task
    361): shown whole or not written, never cut. Counts-only diffs
    carry no text rows and keep their own rule."""
    if isinstance(change, LineCounts):
        return None
    if max(len(full_text_value(change.added)), len(full_text_value(change.removed))) > (
        FULL_TEXT_LIMIT
    ):
        return (
            "This change adds or removes more text than the approval card can show "
            "in full, so nothing was written. Make a smaller change per write, "
            "removing or adding one part at a time."
        )
    return None


def untainted_write_refusal(file: MemoryFile, change: LineChange | LineCounts) -> str | None:
    """The refusal for an untainted memory_write: SOUL.md's card-fit rule,
    and either file's full-text bound (task 361)."""
    if file == "memory":
        return full_text_refusal(change)
    misfit = change_misfit(change)
    if misfit is None:
        return None
    return _STANDING_REFUSALS[misfit].format(name=WRITE_NAMES[file])


def _refused(tool: str, file: str, text: str, reason: RefusalReason) -> ToolResult:
    """A memory write refused before any card, under the name its card carries."""
    standing = tool == "memory_write"
    categories: tuple[ApprovalCategory, ...] = (
        ("memory", "system_settings") if standing else ("memory",)
    )
    title: ApprovalTitleKey = "memory_append" if tool == "memory_append" else "memory_edit"
    return ToolResult(
        text, True, refusal=StepRefusal(reason, categories, title, ApprovalTitleArgs(file=file))
    )


def scheduled_result(tool: str, arguments: JsonObject | None) -> ToolResult:
    """A scheduled run's memory write: the engine hard-refuses every one.

    The step records under the file its card would have named: the one a
    ``memory_write`` asked for; MEMORY.md for the other tools. A write
    naming no known file gets the usage refusal instead, never a step
    recorded under SOUL.md for a file it did not ask for (review-423).
    """
    if tool == "memory_write":
        request = parse_write(arguments or {})
        if isinstance(request, ToolResult):
            return request
        file = WRITE_NAMES[request.file]
    else:
        file = "MEMORY.md"
    return _refused(tool, file, SCHEDULED_REFUSAL, "hard_denied")


def unshowable_result(tool: str, file: str, text: str) -> ToolResult:
    """A write whose change the card cannot show whole (task 319 and 387)."""
    return _refused(tool, file, text, "unshowable")
