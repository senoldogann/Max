"""Durable approval and event types shared by the store and the wire."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, cast

from maxd.json_types import JsonObject

#: The eight permission categories (docs/permissions.md), in catalog order.
type ApprovalCategory = Literal[
    "web_browsing",
    "desktop_control",
    "memory",
    "payment",
    "send",
    "delete",
    "system_settings",
    "run_commands",
]
APPROVAL_CATEGORIES: tuple[ApprovalCategory, ...] = (
    "web_browsing",
    "desktop_control",
    "memory",
    "payment",
    "send",
    "delete",
    "system_settings",
    "run_commands",
)
type ApprovalResolution = Literal["allowed", "denied", "expired"]
#: What one category resolves to under a mode and a policy choice.
type EffectiveResult = Literal["allow", "ask", "block"]
#: A run's start rule: every category's effective result when the run
#: started, in catalog order (docs/permissions.md, task 386). The run
#: takes the stricter of this and the current rule, so a loosening
#: never widens a run already in progress.
type StartRule = tuple[tuple[ApprovalCategory, EffectiveResult], ...]
#: Why a step that was allowed is refused at dispatch time.
type RefusalKind = Literal[
    "ended", "blocked", "permissions_changed", "policy_unreadable", "owner_control"
]


@dataclass(frozen=True, slots=True)
class GateRefusal:
    """A typed dispatch-time refusal: the text for the model, and what
    kind of refusal it is, so callers never guess from the text."""

    kind: RefusalKind
    reason: str
    category: ApprovalCategory | None = None


#: Re-checked after waits and immediately before each step of a
#: multi-step act: ``None`` while the decision still holds, else the
#: typed refusal for that step (task 386).
type LiveCheck = Callable[[], GateRefusal | None]

type ApprovalStatus = Literal["pending", "allowed", "denied", "expired"]
#: Why no card opened for a request, so the gate can answer truthfully
#: instead of reporting an owner decision on a card never shown (task 424):
#: the run is not running, a category is Blocked (or the policy unreadable)
#: at opening time, another card is already waiting for this run, or an
#: earlier card in this run was denied or expired and sticks.
type ApprovalOpenRefusal = Literal[
    "not_running", "blocked", "already_pending", "earlier_denied", "earlier_expired"
]
#: How a decision was made (task 215): signed with the deciding
#: device's proof key, or by its bearer alone on a device with no
#: proof key. None on rows decided before it was recorded.
type DecidedCredentialKind = Literal["bearer", "device_proof"]
#: The closed set of glyphs an approval card may carry. The apps map each
#: kind to their own icon; an unknown kind from a newer engine reads as
#: generic there, so adding a kind here never breaks an older app.
type ApprovalIcon = Literal[
    "browser", "desktop", "mail", "github", "memory", "goal", "settings", "generic"
]
#: The closed set of card-title kinds. The engine sends the kind plus typed
#: arguments and the apps word the question through their catalog (en + tr),
#: so no engine-written sentence becomes the card's headline. An unknown
#: kind from a newer engine reads as generic in the apps.
type ApprovalTitleKey = Literal[
    "browser_open_site",
    "browser_read_site",
    "browser_use_control",
    "browser_submit_form",
    "desktop_read_app",
    "desktop_control_app",
    "settings_change",
    "memory_append",
    "memory_edit",
    "goal_read",
    "goal_update",
    "schedule_create",
    "generic",
]


@dataclass(frozen=True, slots=True)
class ApprovalTitleArgs:
    """The typed values a card title may name: a site, an app, the resolved
    control, a goal or a memory file. Values only, never a sentence; empty
    means the title does not name it."""

    site: str = ""
    app: str = ""
    control: str = ""
    goal: str = ""
    file: str = ""


@dataclass(frozen=True, slots=True)
class ApprovalDetail:
    """One key/value row of the approval card, built by the engine from the
    resolved target. A sensitive row's value arrives already masked; the
    apps mask it again so a raw value can never render."""

    label: str
    value: str
    sensitive: bool = False


@dataclass(frozen=True, slots=True)
class ApprovalRequested:
    approval_id: str
    category: ApprovalCategory
    summary: str
    #: Every applicable category, catalog order; ``category`` is the most
    #: specific one, kept for older readers.
    categories: tuple[ApprovalCategory, ...] = field(kw_only=True)
    #: Card presentation, additive on the wire. Generic on events stored
    #: before it existed; the apps word the title from the kind then.
    title_key: ApprovalTitleKey = "generic"
    title_args: ApprovalTitleArgs = ApprovalTitleArgs()
    icon: ApprovalIcon = "generic"
    details: tuple[ApprovalDetail, ...] = ()


@dataclass(frozen=True, slots=True)
class ApprovalResolved:
    approval_id: str
    status: ApprovalResolution


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    run_id: str
    tool: str
    category: ApprovalCategory
    summary: str
    target: JsonObject
    categories: tuple[ApprovalCategory, ...] = field(kw_only=True)
    title_key: ApprovalTitleKey = "generic"
    title_args: ApprovalTitleArgs = ApprovalTitleArgs()
    icon: ApprovalIcon = "generic"
    details: tuple[ApprovalDetail, ...] = ()


@dataclass(frozen=True, slots=True)
class Approval:
    id: str
    run_id: str
    tool: str
    category: ApprovalCategory
    summary: str
    status: ApprovalStatus
    categories: tuple[ApprovalCategory, ...] = field(kw_only=True)
    created_at: str
    decided_at: str | None
    decided_by_device: int | None
    decided_credential_kind: DecidedCredentialKind | None = None
    #: The run's conversation and its display title, and the schedule when
    #: the run came from one, so the apps can say which chat or scheduled
    #: job an approval belongs to. None on rows read before the list
    #: joined them in.
    conversation_id: str | None = None
    conversation_title: str | None = None
    schedule_id: str | None = None
    #: The card presentation the gate built for this approval. Rows stored
    #: before it existed derive one from their target when listed.
    title_key: ApprovalTitleKey = "generic"
    title_args: ApprovalTitleArgs = ApprovalTitleArgs()
    icon: ApprovalIcon = "generic"
    details: tuple[ApprovalDetail, ...] = ()


def category_of(raw: object) -> ApprovalCategory:
    """Narrow a stored category; an unknown one never allows execution."""
    match raw:
        case (
            "web_browsing"
            | "desktop_control"
            | "memory"
            | "payment"
            | "send"
            | "delete"
            | "system_settings"
            | "run_commands"
        ):
            return cast(ApprovalCategory, raw)
        case _:
            raise ValueError("Unknown approval category.")


def categories_of(raw: object, category: ApprovalCategory) -> tuple[ApprovalCategory, ...]:
    """Validate a stored category set, in catalog order.

    ``raw`` is ``None`` on records written before the set existed; those
    adapt on read to the one category they carry, without rewriting the
    stored record. Anything malformed, empty, duplicated, unknown, or
    missing the primary category fails closed.
    """
    if raw is None:
        return (category,)
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError("Unknown approval categories.")
    found = tuple(category_of(item) for item in cast("list[object] | tuple[object, ...]", raw))
    if len(set(found)) != len(found) or category not in found:
        raise ValueError("Unknown approval categories.")
    return tuple(item for item in APPROVAL_CATEGORIES if item in found)


def resolution_of(raw: object) -> ApprovalResolution:
    match raw:
        case "allowed" | "denied" | "expired":
            return cast(ApprovalResolution, raw)
        case _:
            raise ValueError("Unknown approval resolution.")


def title_key_of(raw: object) -> ApprovalTitleKey:
    match raw:
        case (
            "browser_open_site"
            | "browser_read_site"
            | "browser_use_control"
            | "browser_submit_form"
            | "desktop_read_app"
            | "desktop_control_app"
            | "settings_change"
            | "memory_append"
            | "memory_edit"
            | "goal_read"
            | "goal_update"
            | "schedule_create"
        ):
            return cast(ApprovalTitleKey, raw)
        case _:
            return "generic"


def icon_of(raw: object) -> ApprovalIcon:
    match raw:
        case "browser" | "desktop" | "mail" | "github" | "memory" | "goal" | "settings":
            return cast(ApprovalIcon, raw)
        case _:
            return "generic"
