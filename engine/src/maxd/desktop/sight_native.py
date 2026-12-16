"""A model-only, one-window native capture. The caller must hide the Max pointer."""

# pyright: reportAny=false, reportExplicitAny=false
import sys
from collections.abc import Callable, Iterable, Sequence
from importlib import import_module
from math import isfinite
from pathlib import Path
from threading import Event
from typing import Any, cast

from PIL import Image

from maxd.desktop.ax import AX, Walk, app_element, attribute
from maxd.desktop.errors import DesktopError
from maxd.desktop.protected import input_refused
from maxd.desktop.screen import DisplayAPI, require_ready
from maxd.desktop.sight import (
    MAX_EDGE,
    Picture,
    TextLine,
    blocked_bundle,
    focused_node,
    has_protected_surface,
    pixel_size,
    valid_frame,
)
from maxd.desktop.sight_ocr import read_lines
from maxd.desktop.sight_pixels import picture_from_pixels
from maxd.desktop.types import Snapshot
from maxd.desktop.view.nodes import Frame
from maxd.desktop.window_root import focused_window_key
from maxd.desktop.windows import read_tree

_CAPTURE_WAIT_SECONDS = 1.5
_WINDOW_CHANGED = "The Mac window changed or could not be matched. Look again."
_PROTECTED = "This is a protected or incompletely read Mac window. No picture was returned."


def _response(start: Callable[[Callable[[Any, Any], None]], None]) -> Any:
    ready = Event()
    result: list[tuple[Any, Any]] = []

    def finished(value: Any, error: Any) -> None:
        result.append((value, error))
        ready.set()

    start(finished)
    if not ready.wait(_CAPTURE_WAIT_SECONDS):
        raise DesktopError("The Mac did not answer the screenshot request in time.")
    value, error = result[0]
    if error is not None or value is None:
        raise DesktopError("The Mac could not return a screenshot. Check Screen Recording.")
    return value


def _frame(raw: Any) -> Frame:
    frame = Frame(
        float(raw.origin.x), float(raw.origin.y), float(raw.size.width), float(raw.size.height)
    )
    if not valid_frame(frame):
        raise DesktopError(_WINDOW_CHANGED)
    return frame


def _similar(first: Frame, second: Frame) -> bool:
    return all(
        abs(a - b) <= 1
        for a, b in zip(
            (first.x, first.y, first.width, first.height),
            (second.x, second.y, second.width, second.height),
            strict=True,
        )
    )


def _area(snapshot: Snapshot) -> Frame:
    area = focused_node(snapshot.root).frame
    if area is None or not valid_frame(area):
        raise DesktopError(_WINDOW_CHANGED)
    return area


def _same_native_owner(window: Any, snapshot: Snapshot) -> bool:
    owner = window.owningApplication()
    if owner is None:
        return False
    bundle = str(owner.bundleIdentifier() or "")
    return (
        int(owner.processID()) == snapshot.pid
        and bundle.casefold() == snapshot.app.casefold()
        and not blocked_bundle(bundle)
    )


def select_window(windows: Iterable[Any], snapshot: Snapshot) -> Any:
    """One native window only. Hidden candidates still count as ambiguous."""
    area = _area(snapshot)
    title = focused_node(snapshot.root).title
    found = [
        window
        for window in windows
        if _same_native_owner(window, snapshot)
        and str(window.title() or "") == title
        and _similar(_frame(window.frame()), area)
    ]
    if len(found) != 1 or not found[0].isOnScreen() or int(found[0].windowID()) <= 0:
        raise DesktopError(_WINDOW_CHANGED)
    return found[0]


def check_focus(
    ax: AX, snapshot: Snapshot, known_key: Callable[[object], int | None], data_dir: Path
) -> None:
    """Match the actual focused AX element against the driver's existing identity."""
    if snapshot.truncated or blocked_bundle(snapshot.app) or has_protected_surface(snapshot.root):
        raise DesktopError(_PROTECTED)
    root = app_element(ax, snapshot.pid)
    window = attribute(ax, root, "AXFocusedWindow")
    if window is None or known_key(window) != focused_window_key(snapshot.root):
        raise DesktopError(_WINDOW_CHANGED)
    if attribute(ax, window, "AXMinimized") is True:
        raise DesktopError(_WINDOW_CHANGED)
    walk = Walk(ax, {}, 1)
    fresh = read_tree(ax, root, walk)
    if window != attribute(ax, root, "AXFocusedWindow"):
        raise DesktopError(_WINDOW_CHANGED)
    fresh_window = focused_node(fresh)
    if (
        fresh_window.title != focused_node(snapshot.root).title
        or fresh_window.frame is None
        or not _similar(_area(snapshot), fresh_window.frame)
    ):
        raise DesktopError(_WINDOW_CHANGED)
    document = attribute(ax, window, "AXDocument")
    if (
        walk.truncated
        or has_protected_surface(fresh)
        or input_refused(snapshot.app, document, Path.home(), data_dir)
    ):
        raise DesktopError(_PROTECTED)


def capture_checked(
    snapshot: Snapshot,
    focus: Callable[[], None],
    candidates: Callable[[], Sequence[Any]],
    capture: Callable[[Any], Image.Image],
    read_text: Callable[[Image.Image], tuple[TextLine, ...]] | None,
) -> Picture:
    focus()
    target = select_window(candidates(), snapshot)
    identity = int(target.windowID())
    focus()
    with capture(target) as pixels:
        focus()
        if int(select_window(candidates(), snapshot).windowID()) != identity:
            raise DesktopError(_WINDOW_CHANGED)
        focus()
        return picture_from_pixels(pixels, _area(snapshot), (), read_text)


def _rgb(quartz: Any, data: Any) -> Image.Image:
    width = int(quartz.CGImageGetWidth(data))
    height = int(quartz.CGImageGetHeight(data))
    stride = int(quartz.CGImageGetBytesPerRow(data))
    if (
        min(width, height) <= 0
        or max(width, height) > MAX_EDGE
        or int(quartz.CGImageGetBitsPerPixel(data)) != 32
        or not width * 4 <= stride <= MAX_EDGE * 8
    ):
        raise DesktopError("ScreenCaptureKit returned an unsupported image format.")
    content = bytes(quartz.CGDataProviderCopyData(quartz.CGImageGetDataProvider(data)))
    if len(content) != stride * height:
        raise DesktopError("ScreenCaptureKit returned unexpected image data.")
    return Image.frombuffer("RGB", (width, height), content, "raw", "BGRX", stride, 1)


def _capture(sck: Any, quartz: Any, target: Any, area: Frame) -> Image.Image:
    capture_filter = sck.SCContentFilter.alloc().initWithDesktopIndependentWindow_(target)
    config = sck.SCStreamConfiguration.alloc().init()
    density = float(capture_filter.pointPixelScale())
    if not isfinite(density) or density <= 0:
        raise DesktopError("The Mac reported an invalid screen scale.")
    width, height = pixel_size(area, density)
    config.setWidth_(width)
    config.setHeight_(height)
    config.setShowsCursor_(False)
    config.setIgnoreShadowsSingleWindow_(True)
    config.setPixelFormat_(0x42475241)  # ScreenCaptureKit's 32BGRA.
    capture = sck.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_
    image = _rgb(quartz, _response(lambda finished: capture(capture_filter, config, finished)))
    if image.size != (width, height):
        image.close()
        raise DesktopError("ScreenCaptureKit returned unexpected screenshot dimensions.")
    return image


def capture_focused_window(
    ax: AX,
    snapshot: Snapshot,
    known_key: Callable[[object], int | None],
    data_dir: Path,
    *,
    read_text: bool,
) -> Picture:
    """An isolated window; the caller owns the worker, run gate and pointer guard."""
    if sys.platform != "darwin":
        raise DesktopError("Mac pictures require a Mac display.")
    try:
        quartz = import_module("Quartz")
        sck = import_module("ScreenCaptureKit")
        content = sck.SCShareableContent

        def confirm() -> None:
            require_ready(cast(DisplayAPI, quartz), ax)
            check_focus(ax, snapshot, known_key, data_dir)

        def candidates() -> Sequence[Any]:
            return _response(content.getShareableContentWithCompletionHandler_).windows()

        return capture_checked(
            snapshot,
            confirm,
            candidates,
            lambda target: _capture(sck, quartz, target, _area(snapshot)),
            read_lines if read_text else None,
        )
    except DesktopError:
        raise
    except Exception:
        raise DesktopError("The Mac could not capture that window.") from None
