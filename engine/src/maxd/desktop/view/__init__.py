"""The pure accessibility view pipeline: build, render, skeleton, diff, search.

No PyObjC import: the adapter hands over the tree as :class:`AxNode` values and these
functions turn it into the view the model reads, with stable ``a12`` refs.
"""

from maxd.desktop.view.build import build_view, clean, label_of, value_of
from maxd.desktop.view.diff import ViewDelta, delta, diff, prefers_delta, resolve_ref
from maxd.desktop.view.look import Kind, Presentation, expand_presentation, present
from maxd.desktop.view.nodes import (
    INTERACTIVE_ROLES,
    SECURE_SUBROLE,
    AxNode,
    DesktopView,
    Frame,
    RefTable,
    ViewLimits,
    ViewNode,
    redacted_view,
)
from maxd.desktop.view.render import (
    Line,
    fit_lines,
    is_offscreen,
    lines_by_ref,
    node_line,
    render,
    render_lines,
    role_name,
    search,
)
from maxd.desktop.view.search_view import SEARCH_HIT_LIMIT, search_presentation
from maxd.desktop.view.skeleton import skeleton

__all__ = [
    "INTERACTIVE_ROLES",
    "SEARCH_HIT_LIMIT",
    "SECURE_SUBROLE",
    "AxNode",
    "DesktopView",
    "Frame",
    "Kind",
    "Line",
    "Presentation",
    "RefTable",
    "ViewDelta",
    "ViewLimits",
    "ViewNode",
    "build_view",
    "clean",
    "delta",
    "diff",
    "expand_presentation",
    "fit_lines",
    "is_offscreen",
    "label_of",
    "lines_by_ref",
    "node_line",
    "prefers_delta",
    "present",
    "redacted_view",
    "render",
    "render_lines",
    "resolve_ref",
    "role_name",
    "search",
    "search_presentation",
    "skeleton",
    "value_of",
]
