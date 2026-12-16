"""What one card approval covers (task 311); it never answers past a Block.

Split from :mod:`maxd.agent.tools.approval_gate` (the 400-line limit). One
approval of a card fill binds to the merchant host, the frame host the card
goes into, the vault entry and the amount, so number, expiry and CVC fills
into that frame ask once; a deny or a timeout blocks every further card fill
in the run.
"""

from urllib.parse import urlsplit

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_outcome import GateOutcome
from maxd.browser.driver.fill_secret_logic import amount_as_shown

_CARD_FILLS_DENIED = (
    "The owner did not approve a card fill in this run, so no "
    "further card fills are allowed. Do not retry this or an "
    "equivalent action."
)

_ENDED = "This run has ended. The action was not taken."


CardBinding = tuple[str, str, str | None, str | None]


def card_binding(tool: str, target: ToolTarget) -> CardBinding | None:
    """The (merchant host, entry ref, frame host, amount) a card approval
    binds to (task 311), or ``None`` for every other call. The frame
    host is ``None`` for the merchant page itself. A card fill without a
    ref or a readable host binds nothing and asks every time."""
    if tool != "fill_secret" or target.fill_kind != "card" or not target.fill_entry_ref:
        return None
    host = urlsplit(target.url).hostname
    if not host:
        return None
    return host, target.fill_entry_ref, target.fill_frame_host, target.fill_amount


def card_run_outcome(
    run: RunContext,
    binding: CardBinding | None,
    live: bool,
    allowed: GateOutcome,
) -> GateOutcome | None:
    """The answer an earlier card decision in this run gives, or ``None``.

    A deny or timeout blocks every further card fill; no card is opened
    again. One approval covers number, expiry and CVC on its host, so the
    fill goes on as ``allowed`` unless the run has ended (``live`` false).
    """
    if binding is None:
        return None
    if run.activity.card_fills_denied():
        return GateOutcome(GateDecision(False, _CARD_FILLS_DENIED), reason="owner")
    if run.activity.card_approved(*binding):
        if not live:
            return GateOutcome(GateDecision(False, _ENDED), reason="ended")
        return allowed
    return None


def pay_press_reasks(
    run: RunContext, tool: str, categories: tuple[str, ...], target: ToolTarget
) -> bool:
    """Whether a Pay press must ask again (task 311): the host or the amount
    changed since the card approval. Applies in Full Auto too."""
    if tool != "browser_act" or "payment" not in categories:
        return False
    host = urlsplit(target.url).hostname or ""
    return run.activity.card_pay_reask(host, amount_as_shown(target.name or ""))
