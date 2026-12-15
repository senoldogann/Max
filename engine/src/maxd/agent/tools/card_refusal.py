"""Refuse a tainted write whose stored text its approval card cannot show whole."""

from maxd.agent.run_context import RunContext
from maxd.agent.taint import TAINTED_CARD_REFUSAL
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.gate_categories import applicable_categories
from maxd.agent.tools.gate_refusals import step_refusal
from maxd.agent.tools.registry import ToolResult
from maxd.approvals.card_fit import stored_text_fits_card


def stored_card_refusal(
    run: RunContext, tool: str, name: str | None, stored: tuple[tuple[str, str], ...]
) -> ToolResult | None:
    """The refusal for a tainted write the card cannot show whole, else ``None``.

    The owner approves the stored text itself, so it is refused before the
    gate rather than shown cut: no card is created for it (task 319). It
    records as ``unshowable``, named the way its card would be (task 387).
    """
    if not run.taint.is_set():
        return None
    if all(stored_text_fits_card(value) for _, value in stored):
        return None
    target = ToolTarget("", tool, name=name, stored=stored)
    categories, primary = applicable_categories(tool, target, True)
    refusal = step_refusal("unshowable", run, tool, categories, primary, target)
    return ToolResult(TAINTED_CARD_REFUSAL, True, refusal=refusal)
