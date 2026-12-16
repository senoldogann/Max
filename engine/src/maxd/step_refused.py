"""A refused step, as a typed refusal and as a persisted run event (task 387).

A step can be refused before any approval card exists: a policy Block, an
unreadable policy, the owner holding control of the live view, a native
hard deny (Max itself, a protected app), or text that does not fit the
card the owner would have to read. The model already gets the refusal
text; this is the owner's trace of it, one ``step_refused`` run event per
distinct refusal in a run, recorded by the registry wrapper in
:mod:`maxd.agent.tools.refusal_recording`.

The refusal is carried on the tool result (``ToolResult.refusal``), not
only on the gate decision, so every refused result passes the one
wrapper that writes the event. No private text enters it: categories and
keys only. The title arguments keep the site, app and file a card would
name, never the control or goal name, which is page or owner text, and
never a path or a typed value.

No event is recorded for a run that ended, for a card the owner denied or
did not answer (the resolved card already says Denied or Expired), or
while another card is already waiting: those refusals carry no
``StepRefusal`` at all.
"""

from dataclasses import dataclass, field, replace
from typing import Literal, cast

from maxd.approvals.types import (
    APPROVAL_CATEGORIES,
    ApprovalCategory,
    ApprovalCategoryValue,
    ApprovalTitleArgs,
    ApprovalTitleKey,
    category_of,
    title_key_of,
)
from maxd.json_types import JsonObject
from maxd.tool_step_codes import future_code

RefusalReason = Literal[
    "blocked_by_policy",
    "policy_unreadable",
    "owner_control",
    "hard_denied",
    "unshowable",
]

type DisplayRefusalReason = Literal[RefusalReason, "unknown"]
type DisplayRefusalCategory = Literal[ApprovalCategoryValue, "unknown"]

REFUSAL_REASONS: tuple[RefusalReason, ...] = (
    "blocked_by_policy",
    "policy_unreadable",
    "owner_control",
    "hard_denied",
    "unshowable",
)

type RefusalKey = tuple[
    RefusalReason, tuple[ApprovalCategory, ...], ApprovalTitleKey, tuple[str, str, str]
]


@dataclass(frozen=True, slots=True)
class StepRefusal:
    """Why one step was refused, in closed codes and card keys only.

    ``categories`` is every applicable permission category, catalog
    order, empty when the refusal is not a policy matter (owner control,
    a card-fit refusal). ``title_key`` and ``title_args`` name the step
    the way its approval card would have, so the apps word it in the
    owner's language; the control and goal arguments are dropped here,
    at construction, because they carry page and owner text.
    """

    reason: RefusalReason
    categories: tuple[ApprovalCategory, ...] = ()
    title_key: ApprovalTitleKey = "generic"
    title_args: ApprovalTitleArgs = field(default_factory=ApprovalTitleArgs)

    def __post_init__(self) -> None:
        args = self.title_args
        if args.control or args.goal:
            object.__setattr__(self, "title_args", replace(args, control="", goal=""))

    @property
    def key(self) -> RefusalKey:
        """The distinct-refusal identity: at most one event per key per run."""
        args = self.title_args
        return (self.reason, self.categories, self.title_key, (args.site, args.app, args.file))


@dataclass(frozen=True, slots=True)
class StepRefused:
    """One refused step, as persisted in ``run_events`` and streamed.

    The apps skip event types they do not know, so this trail event
    needs no app change to ship; the activity feed reads it back for
    the row's ``refusal`` field.
    """

    tool: str
    refusal: StepRefusal


@dataclass(frozen=True, slots=True)
class ArchivedRefusal:
    """Display only: a past refusal with a code this build does not know."""

    reason: DisplayRefusalReason
    categories: tuple[DisplayRefusalCategory, ...]
    title_key: ApprovalTitleKey
    title_args: ApprovalTitleArgs
    raw_reason: str | None = field(repr=False)
    raw_categories: tuple[str, ...] | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class ArchivedStepRefused:
    """Never a live gate decision or a deduplication key."""

    tool: str
    refusal: ArchivedRefusal


type RefusalView = StepRefusal | ArchivedRefusal


def step_refused_to_dict(event: StepRefused | ArchivedStepRefused) -> JsonObject:
    """Serialise one refusal, retaining the original stored codes."""
    data = refused_display_fields(event)
    if isinstance(event, ArchivedStepRefused):
        if event.refusal.raw_reason is not None:
            data["reason"] = event.refusal.raw_reason
        if event.refusal.raw_categories is not None:
            data["categories"] = list(event.refusal.raw_categories)
    return data


def refused_display_fields(event: StepRefused | ArchivedStepRefused) -> JsonObject:
    """Only recognized codes or neutral display tokens reach the device."""
    refusal = event.refusal
    args = refusal.title_args
    return {
        "type": "step_refused",
        "tool": event.tool,
        "reason": refusal.reason,
        "categories": list(refusal.categories),
        "title_key": refusal.title_key,
        "title_args": {
            "site": args.site,
            "app": args.app,
            "control": args.control,
            "goal": args.goal,
            "file": args.file,
        },
    }


def _reason_of(raw: object) -> RefusalReason:
    match raw:
        case (
            "blocked_by_policy"
            | "policy_unreadable"
            | "owner_control"
            | "hard_denied"
            | "unshowable"
        ):
            return cast(RefusalReason, raw)
        case _:
            raise ValueError(f"unknown step refusal reason {raw!r}")


def _categories_of(raw: object) -> tuple[ApprovalCategory, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError("step refusal field 'categories' must be a list")
    return tuple(category_of(item) for item in cast("list[object]", raw))


def _title_args_of(raw: object) -> ApprovalTitleArgs:
    if not isinstance(raw, dict):
        return ApprovalTitleArgs()
    args = cast("dict[str, object]", raw)

    def arg(key: str) -> str:
        value = args.get(key)
        return value if isinstance(value, str) else ""

    return ApprovalTitleArgs(
        site=arg("site"), app=arg("app"), control=arg("control"), goal=arg("goal"), file=arg("file")
    )


def refusal_from_dict(data: JsonObject) -> StepRefusal:
    """Parse a refusal strictly; archive replay uses the separate display model."""
    return StepRefusal(
        reason=_reason_of(data.get("reason")),
        categories=_categories_of(data.get("categories")),
        title_key=title_key_of(data.get("title_key")),
        title_args=_title_args_of(data.get("title_args")),
    )


def step_refused_from_dict(data: JsonObject) -> StepRefused:
    """Parse one persisted ``step_refused`` event."""
    tool = data.get("tool")
    if not isinstance(tool, str) or not tool:
        raise ValueError("step refused field 'tool' must be a non-empty string")
    return StepRefused(tool=tool, refusal=refusal_from_dict(data))


def replay_refusal(data: JsonObject) -> RefusalView:
    """Adapt newer diagnostic tokens, not approvals or permission decisions."""
    raw_reason = future_code(data.get("reason"), REFUSAL_REASONS)
    reason: DisplayRefusalReason = "unknown" if raw_reason else _reason_of(data.get("reason"))
    raw = data.get("categories")
    if raw is not None and not isinstance(raw, list):
        raise ValueError("step refusal field 'categories' must be a list")
    categories: list[DisplayRefusalCategory] = []
    originals: list[str] = []
    found_unknown = False
    for value in raw or ():
        unknown = future_code(value, APPROVAL_CATEGORIES)
        if unknown is None:
            category = category_of(value)
            originals.append(category)
            categories.append(category)
        else:
            found_unknown = True
            originals.append(unknown)
            categories.append("unknown")
    if raw_reason is None and not found_unknown:
        return refusal_from_dict(data)
    # Apply the same title-argument redaction as for a known refusal.
    title_key = title_key_of(data.get("title_key"))
    args = _title_args_of(data.get("title_args"))
    return ArchivedRefusal(
        reason,
        tuple(categories),
        title_key,
        replace(args, control="", goal=""),
        raw_reason,
        tuple(originals) if found_unknown else None,
    )


def replay_step_refused(data: JsonObject) -> StepRefused | ArchivedStepRefused:
    """Read a stored refusal without handing archival tokens to a live gate."""
    tool = data.get("tool")
    if not isinstance(tool, str) or not tool:
        raise ValueError("step refused field 'tool' must be a non-empty string")
    refusal = replay_refusal(data)
    if isinstance(refusal, ArchivedRefusal):
        return ArchivedStepRefused(tool, refusal)
    return StepRefused(tool, refusal)
