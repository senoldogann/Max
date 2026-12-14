"""One-shot ScreenCaptureKit adapter, imported only for an authorized read."""

# pyright: reportAny=false, reportExplicitAny=false
import sys
from collections.abc import Callable, Mapping
from importlib import import_module
from pathlib import Path
from threading import Event
from typing import Any, cast

from PIL import Image

from maxd.desktop.ax import AX, app_element, attribute, read_node
from maxd.desktop.front import RunningAppClass
from maxd.desktop.protected import input_refused
from maxd.desktop.screen import DisplayAPI, require_ready
from maxd.desktop.service import DesktopError, Snapshot
from maxd.desktop.sight import (
    MAX_EDGE,
    MIN_EDGE,
    Picture,
    blocked_bundle,
    focused_node,
    has_protected_surface,
    intersection,
    pixel_size,
    valid_frame,
)
from maxd.desktop.sight_ocr import read_lines
from maxd.desktop.sight_pixels import picture_from_pixels
from maxd.desktop.view.nodes import Frame

_CAPTURE_WAIT_SECONDS = 1.5
_WINDOW_CHANGED = "The Mac window changed or could not be matched. Look again."
_PROTECTED = "This is a protected Mac window. No picture was returned."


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
        raise DesktopError("The Mac reported invalid screenshot bounds.")
    return frame


def _similar(first: Frame, second: Frame) -> bool:
    return (
        abs(first.x - second.x) <= 1
        and abs(first.y - second.y) <= 1
        and abs(first.width - second.width) <= 1
        and abs(first.height - second.height) <= 1
    )


def _owner_matches(window: Any, snapshot: Snapshot) -> bool:
    owner = window.owningApplication()
    if owner is None:
        return False
    bundle = str(owner.bundleIdentifier() or "")
    return (
        int(owner.processID()) == snapshot.pid
        and bundle.casefold() == snapshot.app.casefold()
        and not blocked_bundle(bundle)
    )


def _one_window(windows: Any, snapshot: Snapshot, area: Frame, title: str) -> Any:
    found = [
        window
        for window in windows
        if window.isOnScreen()
        and _owner_matches(window, snapshot)
        and _similar(_frame(window.frame()), area)
    ]
    if len(found) > 1 and title:
        found = [window for window in found if str(window.title() or "") == title]
    if len(found) != 1:
        raise DesktopError(_WINDOW_CHANGED)
    window = found[0]
    # A sole geometric match may still be a different same-sized window.
    reported_title = str(window.title() or "")
    if title and reported_title and reported_title != title:
        raise DesktopError(_WINDOW_CHANGED)
    return window


def _confirm_window(ax: AX, snapshot: Snapshot, data_dir: Path) -> tuple[object, Frame]:
    old = focused_node(snapshot.root)
    window = attribute(ax, app_element(ax, snapshot.pid), "AXFocusedWindow")
    if window is None or attribute(ax, window, "AXMinimized") is True:
        raise DesktopError(_WINDOW_CHANGED)
    current = read_node(ax, window, old.key, include_value=False)
    if (
        old.frame is None
        or current.frame is None
        or not _similar(old.frame, current.frame)
        or old.title != current.title
    ):
        raise DesktopError(_WINDOW_CHANGED)
    document = attribute(ax, window, "AXDocument")
    if (
        current.secure()
        or "AXSystemDialog" in (current.role, current.subrole)
        or input_refused(snapshot.app, document, Path.home(), data_dir)
    ):
        raise DesktopError(_PROTECTED)
    return window, current.frame


def _rgb(quartz: Any, cg_image: Any) -> Image.Image:
    width = int(quartz.CGImageGetWidth(cg_image))
    height = int(quartz.CGImageGetHeight(cg_image))
    stride = int(quartz.CGImageGetBytesPerRow(cg_image))
    if (
        min(width, height) <= 0
        or max(width, height) > MAX_EDGE
        or int(quartz.CGImageGetBitsPerPixel(cg_image)) != 32
        or not width * 4 <= stride <= MAX_EDGE * 8
    ):
        raise DesktopError("ScreenCaptureKit returned an unsupported image format.")
    data = bytes(quartz.CGDataProviderCopyData(quartz.CGImageGetDataProvider(cg_image)))
    if len(data) < stride * height:
        raise DesktopError("ScreenCaptureKit returned incomplete image data.")
    return Image.frombuffer("RGB", (width, height), data, "raw", "BGRX", stride, 1)


def _capture(
    sck: Any, quartz: Any, capture_filter: Any, area: Frame, region: Frame | None
) -> Image.Image:
    config = sck.SCStreamConfiguration.alloc().init()
    density = float(capture_filter.pointPixelScale())
    width, height = pixel_size(area, density if density > 0 else 1)
    config.setWidth_(width)
    config.setHeight_(height)
    config.setShowsCursor_(False)
    config.setIgnoreShadowsSingleWindow_(True)
    # ScreenCaptureKit's 32BGRA pixel format is an explicit contract with _rgb.
    config.setPixelFormat_(0x42475241)
    if region is not None:
        config.setSourceRect_(quartz.CGRectMake(region.x, region.y, region.width, region.height))
    capture = sck.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_
    cg = _response(lambda finished: capture(capture_filter, config, finished))
    image = _rgb(quartz, cg)
    if image.size != (width, height):
        raise DesktopError("ScreenCaptureKit returned unexpected screenshot dimensions.")
    return image


def _bundle(appkit: RunningAppClass, pid: int) -> str | None:
    running = appkit.runningApplicationWithProcessIdentifier_(pid)
    return running.bundleIdentifier() if running is not None else None


def _cg_bounds(raw: object) -> Frame | None:
    if not isinstance(raw, Mapping):
        return None
    fields = cast(Mapping[str, object], raw)
    x, y, width, height = (fields.get(key) for key in ("X", "Y", "Width", "Height"))
    if not (
        isinstance(x, (int, float))
        and isinstance(y, (int, float))
        and isinstance(width, (int, float))
        and isinstance(height, (int, float))
    ):
        return None
    bounds = Frame(float(x), float(y), float(width), float(height))
    return bounds if valid_frame(bounds) else None


def _masks(quartz: Any, appkit: RunningAppClass) -> tuple[Frame, ...]:
    options = quartz.kCGWindowListOptionOnScreenOnly | quartz.kCGWindowListExcludeDesktopElements
    rows = quartz.CGWindowListCopyWindowInfo(options, 0)
    if rows is None:
        raise DesktopError("Protected windows could not be checked. No screenshot was returned.")
    hidden: list[Frame] = []
    for row in rows:
        pid = row.get(quartz.kCGWindowOwnerPID)
        if isinstance(pid, int) and not blocked_bundle(_bundle(appkit, int(pid))):
            continue
        if (bounds := _cg_bounds(row.get(quartz.kCGWindowBounds))) is None:
            raise DesktopError(
                "Protected window bounds were unavailable. No screenshot was returned."
            )
        hidden.append(bounds)
    return tuple(hidden)


def _window_picture(
    quartz: Any,
    sck: Any,
    ax: AX,
    shareable: Any,
    snapshot: Snapshot,
    data_dir: Path,
    *,
    with_ocr: bool,
) -> Picture:
    if blocked_bundle(snapshot.app) or has_protected_surface(snapshot.root):
        raise DesktopError(_PROTECTED)
    ax_window, area = _confirm_window(ax, snapshot, data_dir)
    native = _one_window(shareable.windows(), snapshot, area, focused_node(snapshot.root).title)
    capture_filter = sck.SCContentFilter.alloc().initWithDesktopIndependentWindow_(native)
    pixels = _capture(sck, quartz, capture_filter, area, None)
    after_window, after_frame = _confirm_window(ax, snapshot, data_dir)
    if after_window != ax_window or not _similar(area, after_frame):
        raise DesktopError(_WINDOW_CHANGED)
    require_ready(cast(DisplayAPI, quartz), ax)
    return picture_from_pixels(pixels, area, (), read_lines if with_ocr else None)


def _display_picture(
    quartz: Any, sck: Any, ax: AX, appkit: RunningAppClass, shareable: Any, region: Frame | None
) -> Picture:
    display_id = int(quartz.CGMainDisplayID())
    display = next(
        (item for item in shareable.displays() if int(item.displayID()) == display_id), None
    )
    if display is None:
        raise DesktopError("The main Mac screen is unavailable.")
    bounds = _frame(quartz.CGDisplayBounds(display_id))
    area = bounds if region is None else intersection(bounds, region)
    if area is None or min(area.width, area.height) < MIN_EDGE:
        raise DesktopError(
            "The screenshot region must cover at least 16x16 points on the main screen."
        )
    before = _masks(quartz, appkit)
    # Include only already-known non-protected apps; don't expose new or unknown apps.
    allowed = [
        app
        for app in shareable.applications()
        if not blocked_bundle(str(app.bundleIdentifier() or ""))
    ]
    if not allowed:
        raise DesktopError("No allowed applications are available for this screenshot.")
    content_filter = sck.SCContentFilter.alloc()
    capture_filter = content_filter.initWithDisplay_includingApplications_exceptingWindows_(
        display, allowed, []
    )
    relative = (
        Frame(area.x - bounds.x, area.y - bounds.y, area.width, area.height)
        if region is not None
        else None
    )
    pixels = _capture(sck, quartz, capture_filter, area, relative)
    if (
        int(quartz.CGMainDisplayID()) != display_id
        or _frame(quartz.CGDisplayBounds(display_id)) != bounds
    ):
        raise DesktopError("The main Mac screen changed. No screenshot was returned.")
    after = _masks(quartz, appkit)
    require_ready(cast(DisplayAPI, quartz), ax)
    return picture_from_pixels(pixels, area, (*before, *after), read_lines)


def capture_picture(
    data_dir: Path, snapshot: Snapshot | None, region: Frame | None, *, with_ocr: bool
) -> Picture:
    if sys.platform != "darwin":
        raise DesktopError("Mac pictures require a Mac display.")
    try:
        quartz = import_module("Quartz")
        sck = import_module("ScreenCaptureKit")
        ax = cast(AX, import_module("ApplicationServices"))
        appkit = cast(RunningAppClass, import_module("AppKit").NSRunningApplication)
        require_ready(cast(DisplayAPI, quartz), ax)
        content = sck.SCShareableContent
        shareable = _response(
            lambda complete: content.getShareableContentWithCompletionHandler_(complete)
        )
        if snapshot is not None:
            return _window_picture(
                quartz, sck, ax, shareable, snapshot, data_dir, with_ocr=with_ocr
            )
        return _display_picture(quartz, sck, ax, appkit, shareable, region)
    except (ImportError, AttributeError):
        raise DesktopError("Mac screenshot support is not available.") from None
