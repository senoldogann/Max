"""Durable approval and event types shared by the store and the wire."""

from dataclasses import dataclass, field
from typing import Literal, cast

from maxd.json_types import JsonObject

#: The eight permission categories (docs/permissions.md), in catalog order.
ApprovalCategoryValue = Literal[
    "web_browsing",
    "desktop_control",
    "memory",
    "payment",
    "send",
    "delete",
    "system_settings",
    "run_commands",
]
type ApprovalCategory = ApprovalCategoryValue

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
#: Which categories every supported app knows how to describe, and which
#: it does not yet (task 528). The two partition ``APPROVAL_CATEGORIES``:
#: adding a category without placing it in one of them fails the suite.
#: A new category starts in the not-yet set, so its approval pushes
#: offer Deny only; it moves into the known set when the API version
#: that introduced it becomes the oldest supported, i.e. when every
#: supported app knows it.
#: Run Commands (task 319) is newer than every supported app.
CATEGORIES_NOT_YET_KNOWN_TO_SUPPORTED_APPS: frozenset[ApprovalCategory] = frozenset(
    {"run_commands"}
)
CATEGORIES_KNOWN_TO_SUPPORTED_APPS: frozenset[ApprovalCategory] = (
    frozenset(APPROVAL_CATEGORIES) - CATEGORIES_NOT_YET_KNOWN_TO_SUPPORTED_APPS
)
type ApprovalResolution = Literal["allowed", "denied", "expired"]
#: How far an allow reaches (task 392), when the engine offered it.
type ApprovalScope = Literal["once", "run"]


class ScopeNotOfferedError(RuntimeError):
    """A ``scope="run"`` decision on a card that did not offer it."""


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
#: An approval card's decided kind: the credential kinds above, plus
#: ``never_ask`` when the mode resolved the card (task 830), never a
#: phantom owner tap. Secret requests keep the narrower type.
type ApprovalDecidedKind = Literal["bearer", "device_proof", "never_ask"]
#: The closed set of glyphs an approval card may carry. The apps map each
#: kind to their own icon; an unknown kind from a newer engine reads as
#: generic there, so adding a kind here never breaks an older app.
type ApprovalIcon = Literal[
    "browser", "desktop", "mail", "github", "memory", "goal", "settings", "calendar", "generic"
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
    "web_fetch_send",
    "calendar_create_event",
    "calendar_create_reminder",
    "schedule_create",
    "schedule_delete",
    "generic",
]


@dataclass(frozen=True, slots=True)
class ApprovalTitleArgs:
    """The typed values a card title may name: a site, an app, the resolved
    control, a goal, a memory file or a saved login. Values only, never a
    sentence; empty means the title does not name it."""

    site: str = ""
    app: str = ""
    control: str = ""
    goal: str = ""
    file: str = ""
    #: The saved login a fill fills (task 359): entry label and username.
    entry: str = ""
    username: str = ""


#: What a detail row carries. ``command`` rows chunk a shell command;
#: notifications read this field, never the English label, to decide
#: whether Allow and Deny may ride along (review-424-r3).
type ApprovalDetailKind = Literal["detail", "command"]


@dataclass(frozen=True, slots=True)
class ApprovalDetail:
    """One key/value row of the approval card, built by the engine from the
    resolved target. A sensitive row's value arrives already masked; the
    apps mask it again so a raw value can never render."""

    label: str
    value: str
    sensitive: bool = False
    kind: ApprovalDetailKind = "detail"


@dataclass(frozen=True, slots=True)
class ApprovalFullTextRow:
    """Text the owner approves verbatim (task 361), beside ``details``:
    the matching detail row keeps its excerpt, and this row rides
    whole only to a declaring client. Sensitive values arrive masked."""

    label: str
    value: str
    sensitive: bool = False


@dataclass(frozen=True, slots=True)
class ApprovalPresentation:
    """One approval card: title kind and arguments, icon, detail rows."""

    title_key: ApprovalTitleKey
    title_args: ApprovalTitleArgs
    icon: ApprovalIcon
    details: tuple[ApprovalDetail, ...]
    full_text: tuple[ApprovalFullTextRow, ...] = ()
    ask_reason: str | None = None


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
    full_text: tuple[ApprovalFullTextRow, ...] = ()
    #: The "Always allow this site" offer (task 246): the exact
    #: ``scheme://host`` a rule would name, or None when the card
    #: carries no offer. Additive and optional on the wire.
    always_allow_site: str | None = None
    #: "Allow for this run" offered (task 392); False on older events.
    scope_offered: bool = False
    ask_reason: str | None = None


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
    full_text: tuple[ApprovalFullTextRow, ...] = ()
    scope_offered: bool = False
    ask_reason: str | None = None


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
    decided_credential_kind: ApprovalDecidedKind | None = None
    #: The run's conversation and its display title, and the schedule when
    #: the run came from one, so the apps can say which chat or scheduled
    #: job an approval belongs to. None on rows read before the list
    #: joined them in.
    conversation_id: str | None = None
    conversation_title: str | None = None
    schedule_id: str | None = None
    #: The "Always allow this site" offer, as on ApprovalRequested.
    always_allow_site: str | None = None
    #: The card presentation the gate built for this approval. Rows stored
    #: before it existed derive one from their target when listed.
    title_key: ApprovalTitleKey = "generic"
    title_args: ApprovalTitleArgs = ApprovalTitleArgs()
    icon: ApprovalIcon = "generic"
    details: tuple[ApprovalDetail, ...] = ()
    full_text: tuple[ApprovalFullTextRow, ...] = ()
    scope_offered: bool = False
    ask_reason: str | None = None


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
            | "web_fetch_send"
            | "calendar_create_event"
            | "calendar_create_reminder"
            | "schedule_create"
            | "schedule_delete"
        ):
            return cast(ApprovalTitleKey, raw)
        case _:
            return "generic"


def icon_of(raw: object) -> ApprovalIcon:
    match raw:
        case (
            "browser" | "desktop" | "mail" | "github" | "memory" | "goal" | "settings" | "calendar"
        ):
            return cast(ApprovalIcon, raw)
        case _:
            return "generic"
