"""The browser view: the driver wired to the snapshot pipeline, with settled diffs."""

from maxd.browser.view.adapter import BrowserView
from maxd.browser.view.render import PreviousView, RenderedView, render_view

__all__ = ["BrowserView", "PreviousView", "RenderedView", "render_view"]
