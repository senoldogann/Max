"""The browser view: the driver wired to the snapshot pipeline, with settled diffs."""

from maxd.browser.view.adapter import BrowserView, ViewToken
from maxd.browser.view.render import (
    PreviousView,
    RenderedFind,
    RenderedView,
    render_find,
    render_view,
)

__all__ = [
    "BrowserView",
    "PreviousView",
    "RenderedFind",
    "RenderedView",
    "ViewToken",
    "render_find",
    "render_view",
]
