"""Wire schema names for open, display-only replay codes (task 885)."""

from maxd.step_refused import DisplayRefusalReason
from maxd.tool_steps import DisplayStepKind

# The published component names stay stable; the writer types stay strict.
type RefusalReason = DisplayRefusalReason
type ToolStepKind = DisplayStepKind
