"""The pointer's Core Animation layers (task 607): halo, ring, gradient
arrow with its white rim and glow, label pill and comet-trail dots.
Built once by the helper; the stage only moves and animates them."""

from importlib import import_module
from typing import Any

from maxd.desktop.pointer_look import (
    GRADIENT,
    GRADIENT_MID,
    HALO_POINTS,
    LABEL_FONT,
    LABEL_HEIGHT,
    RIM_POINTS,
    RING_RADIUS,
    TRAIL_DOTS,
    arrow,
)

Quartz = import_module("Quartz")
AppKit = import_module("AppKit")


def colour(rgb: tuple[float, float, float], alpha: float = 1.0) -> Any:

    return Quartz.CGColorCreateGenericRGB(rgb[0], rgb[1], rgb[2], alpha)


def make_dot(root: Any, index: int) -> Any:

    size = 9.0 - index * 0.8
    dot = Quartz.CALayer.layer()
    dot.setBounds_(Quartz.CGRectMake(0, 0, size, size))
    dot.setCornerRadius_(size / 2)
    dot.setBackgroundColor_(colour(GRADIENT[1], 0.35 * (1 - index / TRAIL_DOTS)))
    dot.setOpacity_(0.0)
    root.addSublayer_(dot)
    return dot


def make_halo(group: Any) -> Any:

    halo = Quartz.CAGradientLayer.layer()
    halo.setType_(Quartz.kCAGradientLayerRadial)
    halo.setColors_([colour(GRADIENT[0], 0.45), colour(GRADIENT[1], 0.0)])
    halo.setLocations_([0.0, 1.0])
    halo.setBounds_(Quartz.CGRectMake(0, 0, HALO_POINTS, HALO_POINTS))
    halo.setCornerRadius_(HALO_POINTS / 2)
    group.addSublayer_(halo)
    return halo


def make_ring(group: Any) -> Any:

    ring = Quartz.CAShapeLayer.layer()
    ring.setBounds_(Quartz.CGRectMake(0, 0, RING_RADIUS * 2, RING_RADIUS * 2))
    ring.setPath_(
        Quartz.CGPathCreateWithEllipseInRect(
            Quartz.CGRectMake(0, 0, RING_RADIUS * 2, RING_RADIUS * 2), None
        )
    )
    ring.setFillColor_(colour(GRADIENT[1], 0.18))
    ring.setStrokeColor_(colour(GRADIENT[1]))
    ring.setLineWidth_(2.0)
    ring.setOpacity_(0.0)
    group.addSublayer_(ring)
    return ring


def make_guide(root: Any) -> Any:
    """The guide outline (task 692): one shape layer the stage frames
    around an element — an ellipse for point, a rounded box for
    highlight — under the arrow, hidden until a guide shows it."""
    guide = Quartz.CAShapeLayer.layer()
    guide.setFillColor_(colour(GRADIENT[1], 0.12))
    guide.setStrokeColor_(colour(GRADIENT[1]))
    guide.setLineWidth_(2.5)
    guide.setHidden_(True)
    root.addSublayer_(guide)
    return guide


def make_arrow(group: Any) -> Any:
    """The gradient arrow and its rim in one layer anchored at the tip,
    so the thinking rock turns around the tip, not the middle."""
    width = max(x for x, _ in arrow())
    height = max(y for _, y in arrow())
    path = Quartz.CGPathCreateMutable()
    for index, (x, y) in enumerate(arrow()):
        if index == 0:
            Quartz.CGPathMoveToPoint(path, None, x, height - y)
        else:
            Quartz.CGPathAddLineToPoint(path, None, x, height - y)
    Quartz.CGPathCloseSubpath(path)
    body = Quartz.CALayer.layer()
    body.setBounds_(Quartz.CGRectMake(0, 0, width, height))
    body.setAnchorPoint_(Quartz.CGPointMake(0.0, 1.0))
    body.setPosition_(Quartz.CGPointMake(0.0, 0.0))
    gradient = Quartz.CAGradientLayer.layer()
    gradient.setFrame_(Quartz.CGRectMake(0, 0, width, height))
    gradient.setColors_([colour(stop) for stop in GRADIENT])
    gradient.setLocations_([0.0, GRADIENT_MID, 1.0])
    gradient.setStartPoint_(Quartz.CGPointMake(0.0, 1.0))
    gradient.setEndPoint_(Quartz.CGPointMake(0.6, 0.0))
    mask = Quartz.CAShapeLayer.layer()
    mask.setFrame_(Quartz.CGRectMake(0, 0, width, height))
    mask.setPath_(path)
    gradient.setMask_(mask)
    body.addSublayer_(gradient)
    rim = Quartz.CAShapeLayer.layer()
    rim.setFrame_(Quartz.CGRectMake(0, 0, width, height))
    rim.setPath_(path)
    rim.setFillColor_(colour(GRADIENT[1], 0.0))
    rim.setStrokeColor_(colour((1.0, 1.0, 1.0)))
    rim.setLineWidth_(RIM_POINTS)
    rim.setLineJoin_(Quartz.kCALineJoinRound)
    rim.setShadowColor_(colour(GRADIENT[1]))
    rim.setShadowOpacity_(0.9)
    rim.setShadowRadius_(9.0)
    rim.setShadowOffset_(Quartz.CGSizeMake(0, 0))
    body.addSublayer_(rim)
    group.addSublayer_(body)
    return body


def make_label(group: Any, font: Any) -> tuple[Any, Any]:

    pill = Quartz.CALayer.layer()
    pill.setBackgroundColor_(colour(GRADIENT[2], 0.94))
    pill.setCornerRadius_(LABEL_HEIGHT / 2)
    pill.setBorderColor_(colour((1.0, 1.0, 1.0), 0.55))
    pill.setBorderWidth_(1.0)
    pill.setHidden_(True)
    text = Quartz.CATextLayer.layer()
    text.setFont_(font)
    text.setFontSize_(LABEL_FONT)
    text.setForegroundColor_(colour((1.0, 1.0, 1.0)))
    text.setAlignmentMode_(Quartz.kCAAlignmentCenter)
    text.setTruncationMode_(Quartz.kCATruncationEnd)
    text.setContentsScale_(float(AppKit.NSScreen.mainScreen().backingScaleFactor()))
    pill.addSublayer_(text)
    group.addSublayer_(pill)
    return pill, text
