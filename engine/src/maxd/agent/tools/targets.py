"""Classify resolved targets before an operation can enter the gate."""

from collections.abc import Sequence

from maxd.agent.gate.classifier import FormField, GateTarget, classify
from maxd.agent.tools.gate import ToolTarget

RISKY_BATCH = "This batch has a risky step. Send that step alone."


def risky_batch(tool: str, targets: Sequence[ToolTarget]) -> bool:
    if len(targets) < 2:
        return False
    return any(classify(_classifier_target(tool, target)).risky for target in targets)


def _classifier_target(tool: str, target: ToolTarget) -> GateTarget:
    return GateTarget(
        tool_name=tool,
        url=target.url,
        action=target.action,
        element_role=target.role or "",
        element_name=target.name or "",
        app_bundle_id=target.app_bundle_id or "",
        key=target.key or "",
        form_fields=tuple(FormField(name=name) for name in target.fields),
    )
