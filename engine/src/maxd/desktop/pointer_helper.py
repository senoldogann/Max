"""The pointer helper process: draws Max's arrow (task 607).

Started by maxd as its child, fed one JSON command per line (see
:mod:`maxd.desktop.pointer`), answering ``hidden <n>``. One click-through,
borderless, always-on-top panel spanning the screens; never activates,
never takes a click, never touches the owner's pointer, reads nothing of
the screen and takes no permission. The look and its timings are the
owner's mockup, as constants in :mod:`maxd.desktop.pointer_look`; with
Reduce Motion there is no breathing, rocking or trail and the arrow jumps.
The panel is deliberately not sharing-excluded, so the owner's live view
shows it; a model screenshot uses the hide/reveal bracket instead.
"""

import math
import sys
import threading
from importlib import import_module
from typing import Any

from maxd.desktop.pointer import Fades, PointerCommand, hidden_line, read_command
from maxd.desktop.pointer_layers import (
    make_arrow,
    make_dot,
    make_guide,
    make_halo,
    make_label,
    make_ring,
)
from maxd.desktop.pointer_look import (
    BREATHE_MOVING_SECONDS,
    BREATHE_SECONDS,
    FADE_SECONDS,
    GLIDE_SECONDS,
    GUIDE_SECONDS,
    HIDE_CHECK_SECONDS,
    HIDE_CHECKS,
    IDLE_SECONDS,
    LABEL_CHARS,
    LABEL_FONT,
    LABEL_GAP_X,
    LABEL_GAP_Y,
    LABEL_HEIGHT,
    LABEL_PAD,
    LABEL_ROOM,
    RING_SCALE,
    RING_SECONDS,
    ROCK_DEGREES,
    ROCK_SECONDS,
    TRAIL_DOTS,
    TRAIL_LAG_SECONDS,
    curve_control,
    label_flips,
)

# Loaded by name, as in live/desktop_native: this module only runs on a
# Mac, and the type checker has no AppKit to resolve on other platforms.
AppKit = import_module("AppKit")
Quartz = import_module("Quartz")
AppHelper = import_module("PyObjCTools.AppHelper")


class _Stage:  # pragma: no cover - draws on the screen; commands are unit-tested
    """The helper's panel (main thread): one pointer, glided, rippled,
    rocked, hidden and faded. Layer space is the panel's, y up from
    the bottom left of the union of the screens; command points are
    y down from the top left of the main screen."""

    def __init__(self) -> None:

        self._union = self._screens_union()
        x, y, width, height = self._union
        panel = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(x, y, width, height),
            AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
            AppKit.NSBackingStoreBuffered,
            False,
        )
        panel.setOpaque_(False)
        panel.setBackgroundColor_(AppKit.NSColor.clearColor())
        panel.setLevel_(AppKit.NSScreenSaverWindowLevel)
        panel.setIgnoresMouseEvents_(True)
        panel.setHasShadow_(False)
        panel.setReleasedWhenClosed_(False)
        panel.setCollectionBehavior_(
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | AppKit.NSWindowCollectionBehaviorStationary
            | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
            | AppKit.NSWindowCollectionBehaviorIgnoresCycle
        )
        view = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, height))
        view.setWantsLayer_(True)
        panel.setContentView_(view)
        self._panel = panel
        self._root = view.layer()
        self._font = AppKit.NSFont.systemFontOfSize_weight_(LABEL_FONT, AppKit.NSFontWeightMedium)
        self._trail = [make_dot(self._root, index) for index in range(TRAIL_DOTS)]
        self._guide = make_guide(self._root)
        self._group = Quartz.CALayer.layer()
        self._root.addSublayer_(self._group)
        self._halo = make_halo(self._group)
        self._ring = make_ring(self._group)
        self._arrow = make_arrow(self._group)
        self._pill, self._text = make_label(self._group, self._font)
        panel.setAlphaValue_(0.0)
        self._at: tuple[float, float] | None = None  # tip, command points
        self._hidden = False
        self._fades = Fades()
        self._label_width = 0.0

    # -- construction -------------------------------------------------

    def _screens_union(self) -> tuple[float, float, float, float]:

        frames = [screen.frame() for screen in AppKit.NSScreen.screens()]
        left = min(frame.origin.x for frame in frames)
        bottom = min(frame.origin.y for frame in frames)
        right = max(frame.origin.x + frame.size.width for frame in frames)
        top = max(frame.origin.y + frame.size.height for frame in frames)
        return (left, bottom, right - left, top - bottom)

    # -- commands -----------------------------------------------------

    def handle(self, command: PointerCommand) -> None:

        if command.op in ("move", "thinking", "rest"):
            self._guide.setHidden_(True)  # acting or resting clears a guide
        match command.op:
            case "move":
                self._move(command)
            case "guide":
                self._guide_to(command)
            case "thinking":
                self._thinking(command.label)
            case "hide":
                self._panel.orderOut_(None)
                self._hidden = True
                self._answer_hidden(command.number, HIDE_CHECKS)
            case "reveal":
                self._hidden = False
                step = self._fades.revealed()
                if step is not None:
                    self._panel.orderFrontRegardless()
                    AppHelper.callLater(IDLE_SECONDS, self._fade, step)
            case "rest":
                self._fade(self._fades.steps)

    def _answer_hidden(self, number: int, checks_left: int) -> None:
        """Answers ``hidden <n>`` only once the window server no longer
        lists the panel on screen. ``orderOut_`` returns before the server
        applies it, so answering at once let a model capture still hold
        the arrow (found by the lead's Mac run of test_pointer_mac.py).
        A panel still on screen after the last check gets no answer: maxd
        then stops the helper, so a capture never contains the pointer."""
        if not self._panel_on_screen():
            sys.stdout.write(hidden_line(number) + "\n")
            sys.stdout.flush()
        elif checks_left > 0:
            AppHelper.callLater(HIDE_CHECK_SECONDS, self._answer_hidden, number, checks_left - 1)

    def _panel_on_screen(self) -> bool:

        windows = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionIncludingWindow, self._panel.windowNumber()
        )
        return any(bool(window.get("kCGWindowIsOnscreen")) for window in list(windows or []))

    def _reduce_motion(self) -> bool:

        workspace = AppKit.NSWorkspace.sharedWorkspace()
        return bool(workspace.accessibilityDisplayShouldReduceMotion())

    def _primary_height(self) -> float:

        return float(AppKit.NSScreen.screens()[0].frame().size.height)

    def _layer_point(self, x: float, y: float) -> tuple[float, float]:
        """Command point (y down, main screen) in panel layer space."""
        return (x - self._union[0], self._primary_height() - y - self._union[1])

    def _screen_right(self, x: float, y: float) -> float:

        up = self._primary_height() - y
        for screen in AppKit.NSScreen.screens():
            frame = screen.frame()
            if frame.origin.x <= x < frame.origin.x + frame.size.width and (
                frame.origin.y <= up < frame.origin.y + frame.size.height
            ):
                return float(frame.origin.x + frame.size.width)
        return float(AppKit.NSScreen.screens()[0].frame().size.width)

    def _lay_out_label(self, label: str, tip_x: float, tip_y: float) -> None:

        width = 0.0
        if label:
            attributes = {AppKit.NSFontAttributeName: self._font}
            measured = float(
                AppKit.NSAttributedString.alloc()
                .initWithString_attributes_(label[:LABEL_CHARS], attributes)
                .size()
                .width
            )
            width = min(math.ceil(measured) + 2 * LABEL_PAD, LABEL_ROOM)
        flipped = width > 0.0 and label_flips(tip_x, width, self._screen_right(tip_x, tip_y))
        left = -LABEL_GAP_X - width if flipped else LABEL_GAP_X
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        self._pill.setFrame_(
            Quartz.CGRectMake(left, -LABEL_GAP_Y - LABEL_HEIGHT, width, LABEL_HEIGHT)
        )
        rise = (LABEL_HEIGHT - LABEL_FONT * 1.25) / 2
        self._text.setFrame_(
            Quartz.CGRectMake(LABEL_PAD / 2, rise, width - LABEL_PAD, LABEL_FONT * 1.3)
        )
        self._text.setString_(label)
        self._pill.setHidden_(width == 0.0)
        Quartz.CATransaction.commit()
        self._label_width = width

    def _guide_to(self, command: PointerCommand) -> None:
        """Circle or box the element's frame and glide the arrow to its
        centre, labelled, for GUIDE_SECONDS; posts no input (task 692).
        The next act, a rest or the fade clears it."""
        pad = 6.0 if command.style == "point" else 4.0
        width, height = command.width + 2 * pad, command.height + 2 * pad
        left, bottom = self._layer_point(command.x - pad, command.y + command.height + pad)
        rect = Quartz.CGRectMake(0, 0, width, height)
        path = (
            Quartz.CGPathCreateWithEllipseInRect(rect, None)
            if command.style == "point"
            else Quartz.CGPathCreateWithRoundedRect(rect, 8.0, 8.0, None)
        )
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        self._guide.setFrame_(Quartz.CGRectMake(left, bottom, width, height))
        self._guide.setPath_(path)
        self._guide.setHidden_(False)
        Quartz.CATransaction.commit()
        centre = PointerCommand(
            op="move",
            x=command.x + command.width / 2,
            y=command.y + command.height / 2,
            label=command.label,
        )
        self._move(centre, GUIDE_SECONDS)

    def _show(self, seconds: float = IDLE_SECONDS) -> int:
        step = self._fades.stepped()
        if not self._hidden:
            self._panel.orderFrontRegardless()
        self._panel.setAlphaValue_(1.0)
        self._panel.animator().setAlphaValue_(1.0)

        AppHelper.callLater(seconds, self._fade, step)
        return step

    def _breathe(self, moving: bool) -> None:

        self._halo.removeAnimationForKey_("breathe")
        if self._reduce_motion():
            self._halo.setOpacity_(0.7)
            return
        period = BREATHE_MOVING_SECONDS if moving else BREATHE_SECONDS
        scale = Quartz.CABasicAnimation.animationWithKeyPath_("transform.scale")
        scale.setFromValue_(0.82)
        scale.setToValue_(1.0)
        fade = Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
        fade.setFromValue_(0.55)
        fade.setToValue_(1.0)
        both = Quartz.CAAnimationGroup.animation()
        both.setAnimations_([scale, fade])
        both.setDuration_(period / 2)
        both.setAutoreverses_(True)
        both.setRepeatCount_(float("inf"))
        self._halo.addAnimation_forKey_(both, "breathe")

    def _rock(self, on: bool) -> None:

        layer = self._arrow
        layer.removeAnimationForKey_("rock")
        if on and not self._reduce_motion():
            rock = Quartz.CABasicAnimation.animationWithKeyPath_("transform.rotation.z")
            rock.setFromValue_(math.radians(ROCK_DEGREES[0]))
            rock.setToValue_(math.radians(ROCK_DEGREES[1]))
            rock.setDuration_(ROCK_SECONDS / 2)
            rock.setAutoreverses_(True)
            rock.setRepeatCount_(float("inf"))
            rock.setTimingFunction_(
                Quartz.CAMediaTimingFunction.functionWithName_(
                    Quartz.kCAMediaTimingFunctionEaseInEaseOut
                )
            )
            layer.addAnimation_forKey_(rock, "rock")

    def _move(self, command: PointerCommand, seconds: float = IDLE_SECONDS) -> None:

        self._lay_out_label(command.label, command.x, command.y)
        end = self._layer_point(command.x, command.y)
        start = self._layer_point(*self._at) if self._at is not None else end
        gliding = self._at is not None and self._fades.shown and not self._reduce_motion()
        self._at = (command.x, command.y)
        self._show(seconds)
        self._rock(False)
        self._breathe(gliding)
        if not gliding:
            self._place(end)
            if command.click:
                self._ripple()
            return
        path = Quartz.CGPathCreateMutable()
        Quartz.CGPathMoveToPoint(path, None, *start)
        Quartz.CGPathAddQuadCurveToPoint(path, None, *curve_control(start, end), *end)
        glide = Quartz.CAKeyframeAnimation.animationWithKeyPath_("position")
        glide.setPath_(path)
        glide.setDuration_(GLIDE_SECONDS)
        glide.setTimingFunction_(
            Quartz.CAMediaTimingFunction.functionWithControlPoints____(0.16, 0.84, 0.3, 1.0)
        )
        self._group.addAnimation_forKey_(glide, "glide")
        self._place(end)
        for index, dot in enumerate(self._trail):
            lagged = Quartz.CAKeyframeAnimation.animationWithKeyPath_("position")
            lagged.setPath_(path)
            lagged.setDuration_(GLIDE_SECONDS)
            lagged.setBeginTime_(Quartz.CACurrentMediaTime() + (index + 1) * TRAIL_LAG_SECONDS)
            lagged.setTimingFunction_(glide.timingFunction())
            dot.setPosition_(Quartz.CGPointMake(*start))
            dot.setOpacity_(1.0)
            dot.addAnimation_forKey_(lagged, "trail")
            AppHelper.callLater(
                GLIDE_SECONDS + (index + 1) * TRAIL_LAG_SECONDS, dot.setOpacity_, 0.0
            )
        AppHelper.callLater(GLIDE_SECONDS, self._breathe, False)
        if command.click:
            AppHelper.callLater(GLIDE_SECONDS, self._ripple)

    def _place(self, point: tuple[float, float]) -> None:

        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        self._group.setPosition_(Quartz.CGPointMake(*point))
        Quartz.CATransaction.commit()

    def _thinking(self, label: str) -> None:
        if self._at is None:
            return  # Nowhere to rock yet; the first step places it.
        self._lay_out_label(label, *self._at)
        self._show()
        self._breathe(False)
        self._rock(True)

    def _ripple(self) -> None:

        if self._reduce_motion():
            fade = Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
            fade.setFromValue_(0.9)
            fade.setToValue_(0.0)
            fade.setDuration_(RING_SECONDS)
            self._ring.addAnimation_forKey_(fade, "ripple")
            return
        grow = Quartz.CABasicAnimation.animationWithKeyPath_("transform.scale")
        grow.setFromValue_(RING_SCALE[0])
        grow.setToValue_(RING_SCALE[1])
        fade = Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
        fade.setFromValue_(0.9)
        fade.setToValue_(0.0)
        both = Quartz.CAAnimationGroup.animation()
        both.setAnimations_([grow, fade])
        both.setDuration_(RING_SECONDS)
        both.setTimingFunction_(
            Quartz.CAMediaTimingFunction.functionWithName_(Quartz.kCAMediaTimingFunctionEaseOut)
        )
        self._ring.addAnimation_forKey_(both, "ripple")

    def _fade(self, step: int) -> None:

        if not self._fades.due(step):
            return
        self._guide.setHidden_(True)
        self._rock(False)
        panel = self._panel

        def change(context: Any) -> None:
            context.setDuration_(FADE_SECONDS)
            panel.animator().setAlphaValue_(0.0)

        def gone() -> None:
            if not self._fades.shown:
                panel.orderOut_(None)

        AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(change, gone)


def main() -> None:  # pragma: no cover - the helper process
    """An accessory application that draws what it reads, a command a
    line, and ends when its input closes."""

    application = AppKit.NSApplication.sharedApplication()
    application.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    stage = _Stage()

    def read() -> None:
        for line in sys.stdin:
            command = read_command(line)
            if command is not None:
                AppHelper.callAfter(stage.handle, command)
        AppHelper.callAfter(AppHelper.stopEventLoop)

    threading.Thread(target=read, name="pointer-commands", daemon=True).start()
    AppHelper.runEventLoop(installInterrupt=False)


if __name__ == "__main__":
    main()
