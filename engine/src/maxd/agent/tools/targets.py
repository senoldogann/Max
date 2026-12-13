"""Classify resolved targets before an operation can enter the gate."""

from collections.abc import Sequence

from maxd.agent.gate.classifier import FormField, GateTarget
from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget

RISKY_BATCH = "This batch has a risky step. Send that step alone."

# The classifier only needs the typed text's shape (a newline commits in
# some apps), so it carries a bounded copy, never the whole step text.
_TYPED_TEXT_LIMIT = 4000


def risky_batch(gate: Gate, run: RunContext, tool: str, targets: Sequence[ToolTarget]) -> bool:
    """Whether a multi-step batch holds a step the owner would be asked about.

    Such a step must be sent alone so the owner approves exactly that
    step. A batch nobody would be asked about (Full Auto with Inherit,
    or an Allow on the step's category) runs whole.
    """
    if len(targets) < 2:
        return False
    return any(gate.asks_for_risk(run, tool, target) for target in targets)


def classifier_target(tool: str, target: ToolTarget) -> GateTarget:
    return GateTarget(
        tool_name=tool,
        url=target.url,
        action=target.action,
        element_role=target.role or "",
        element_name=target.name or "",
        app_bundle_id=target.app_bundle_id or "",
        key=target.key or "",
        form_fields=tuple(FormField(name=name) for name in target.fields),
        typed_text=_bounded_typed_text(target.text),
        local_network=target.local_network,
    )


def _bounded_typed_text(text: str | None) -> str:
    if not text:
        return ""
    if len(text) <= _TYPED_TEXT_LIMIT:
        return text
    head = text[:_TYPED_TEXT_LIMIT]
    # Truncating must not drop the commit signal: a newline past the bound
    # still runs or sends, so keep one in place of the last character.
    if "\n" not in head and "\r" not in head and ("\n" in text or "\r" in text):
        return head[:-1] + "\n"
    return head
