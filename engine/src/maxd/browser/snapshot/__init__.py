"""The pure snapshot pipeline: parsing, viewport pruning, compaction, diffing, search, fencing.

No Playwright import: the driver hands over the raw ``aria_snapshot(mode="ai", boxes=True)`` text
and these functions turn it into the view the model reads.
"""

from maxd.browser.snapshot.nodes import (
    Box,
    Dropdown,
    DropdownOption,
    SnapshotLine,
    ViewDiff,
    fed_lines,
    line_for_ref,
    parent_indexes,
    parse_snapshot,
)
from maxd.browser.snapshot.options import (
    HIDDEN_VALUE,
    OptionEntry,
    closest_first,
    entries_of,
    filled_fields,
    fold_options,
    has_option,
    hide_values,
    render_options,
)
from maxd.browser.snapshot.render import (
    VIEW_BUDGET_CHARS,
    count_refs,
    diff_views,
    find_lines,
    fit_to_budget,
    link_lines,
    prefer_diff,
    render_diff,
    render_lines,
)
from maxd.browser.snapshot.text import controls_near, fence_untrusted, squeeze_text
from maxd.browser.snapshot.viewport import (
    VIEWPORT_MARGIN_PX,
    frame_origins,
    overlay_lines,
    redrawn_ref,
    refs_at_point,
    viewport_filter,
)

__all__ = [
    "HIDDEN_VALUE",
    "VIEWPORT_MARGIN_PX",
    "VIEW_BUDGET_CHARS",
    "Box",
    "Dropdown",
    "DropdownOption",
    "OptionEntry",
    "SnapshotLine",
    "ViewDiff",
    "closest_first",
    "controls_near",
    "count_refs",
    "diff_views",
    "entries_of",
    "fed_lines",
    "fence_untrusted",
    "filled_fields",
    "find_lines",
    "fit_to_budget",
    "fold_options",
    "frame_origins",
    "has_option",
    "hide_values",
    "line_for_ref",
    "link_lines",
    "overlay_lines",
    "parent_indexes",
    "parse_snapshot",
    "prefer_diff",
    "redrawn_ref",
    "refs_at_point",
    "render_diff",
    "render_lines",
    "render_options",
    "squeeze_text",
    "viewport_filter",
]
