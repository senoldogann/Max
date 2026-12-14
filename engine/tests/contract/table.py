"""The contract's independent expectation table and probe map (task 367).

An explicit choice is itself in every mode; Inherit under Ask Risky
asks for five categories and allows the other three; Inherit under
Full Auto allows. Spelled out here, never derived from
``effective_result``, so the suite can disagree with the code.
"""

from collections.abc import Mapping

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.types import EffectiveResult
from maxd.schedules.models import ApprovalMode
from maxd.store.policy import CATEGORIES, CategoryId, Choice

#: The independent expectation table: an explicit choice is itself in
#: every mode; Inherit under Ask Risky asks for these five and allows
#: the other three; Inherit under Full Auto allows. Spelled out here,
#: never derived from ``effective_result``, so the suite can disagree
#: with the code.
ASK_RISKY_INHERIT_ASKS: frozenset[CategoryId] = frozenset(
    {"payment", "send", "delete", "system_settings", "run_commands"}
)
RANK: dict[EffectiveResult, int] = {"allow": 0, "ask": 1, "block": 2}
CHOICES: tuple[Choice, ...] = ("inherit", "allow", "ask", "block")
MODES: tuple[ApprovalMode, ...] = ("ask_risky", "full_auto")

#: What each probe rides on, in catalog order. The web probe opens the
#: local page, so System settings applies to it too; the risk probes
#: ride on ``desktop_act``, so Mac control applies to them too.
APPLICABLE: dict[CategoryId, tuple[CategoryId, ...]] = {
    "web_browsing": ("web_browsing", "system_settings"),
    "desktop_control": ("desktop_control",),
    "memory": ("memory",),
    "payment": ("desktop_control", "payment"),
    "send": ("desktop_control", "send"),
    "delete": ("desktop_control", "delete"),
    "system_settings": ("desktop_control", "system_settings"),
    "run_commands": ("run_commands",),
}
#: The categories the probe's first call carries: a risk probe looks
#: first, and that look is Mac control alone.
FIRST_CALL: dict[CategoryId, tuple[CategoryId, ...]] = {
    **APPLICABLE,
    "payment": ("desktop_control",),
    "send": ("desktop_control",),
    "delete": ("desktop_control",),
    "system_settings": ("desktop_control",),
}
#: The carrier set to Allow while arranging, so the probed category is
#: the one deciding in the base matrix.
CARRIER: dict[CategoryId, CategoryId | None] = {
    "web_browsing": "system_settings",
    "desktop_control": None,
    "memory": None,
    "payment": "desktop_control",
    "send": "desktop_control",
    "delete": "desktop_control",
    "system_settings": "desktop_control",
    "run_commands": None,
}
DESKTOP_LABELS: dict[CategoryId, str] = {
    "payment": "Pay now",
    "send": "Send reply",
    "delete": "Delete item",
}


def expected(category: CategoryId, choice: Choice, mode: ApprovalMode) -> EffectiveResult:
    """The table's decision for one category, choice and mode."""
    if choice != "inherit":
        return choice
    if mode == "ask_risky" and category in ASK_RISKY_INHERIT_ASKS:
        return "ask"
    return "allow"


def expected_for(
    categories: tuple[CategoryId, ...], choices: Mapping[CategoryId, Choice], mode: ApprovalMode
) -> EffectiveResult:
    """Block beats Ask beats Allow across the applicable categories."""
    return max((expected(c, choices[c], mode) for c in categories), key=lambda r: RANK[r])


def probe_targets(page_url: str) -> dict[CategoryId, ToolTarget]:
    """The resolved target each probe presents, for classify checks."""
    return {
        "web_browsing": ToolTarget(page_url, "navigate"),
        "desktop_control": ToolTarget("", "look", app_bundle_id="test.editor"),
        "memory": ToolTarget("", "memory_write", name="memory"),
        "payment": ToolTarget("", "click", "AXButton", "Pay now", app_bundle_id="test.editor"),
        "send": ToolTarget("", "click", "AXButton", "Send reply", app_bundle_id="test.editor"),
        "delete": ToolTarget("", "click", "AXButton", "Delete item", app_bundle_id="test.editor"),
        "system_settings": ToolTarget(
            "", "press", "AXTextArea", "", app_bundle_id="com.apple.Terminal", key="return"
        ),
        "run_commands": ToolTarget("", "run_commands"),
    }


assert set(APPLICABLE) == set(CATEGORIES), "every category needs a probe"
