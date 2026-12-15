"""The gate's typed inputs and verdict, shared by classifier and judge."""

from dataclasses import dataclass, field
from enum import StrEnum


class RiskCategory(StrEnum):
    PAYMENT = "payment"
    SEND = "send"
    DELETE = "delete"
    SYSTEM_SETTINGS = "system_settings"
    # A click the patterns and the form judge could not read. It asks
    # like a send instead of allowing (see gate/judge.py); it is not a
    # wire category, so no app or policy row names it.
    UNKNOWN = "unknown"
    NONE = "none"


@dataclass(frozen=True)
class FormField:
    """One field of the form the target belongs to, if any."""

    name: str = ""
    field_type: str = ""
    autocomplete: str = ""


@dataclass(frozen=True)
class GateTarget:
    """The resolved target of one tool call, as the gate sees it.

    ``key`` is the key a ``press`` action sends ("Enter", "Meta+Enter").
    ``typed_text`` is the bounded typed text: classified, never logged or
    in the repr. ``local_network``: the driver saw the page served from a
    local address even though its URL names a public host.
    """

    tool_name: str
    action: str
    url: str = ""
    element_role: str = ""
    element_name: str = ""
    form_fields: tuple[FormField, ...] = ()
    app_bundle_id: str = ""
    key: str = ""
    typed_text: str = field(default="", repr=False)
    local_network: bool = False


@dataclass(frozen=True)
class RiskVerdict:
    risky: bool
    category: RiskCategory
    reason: str
