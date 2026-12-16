"""The pointer's look: the owner's mockup as constants and pure geometry (task 607)."""

import math

#: The label beside the arrow, at most this many characters on one line.
LABEL_CHARS = 56
#: Seconds the pointer stays after its last step, and the fade's length.
IDLE_SECONDS = 3.0
#: How long a desktop_point guide stays before it fades (task 692).
GUIDE_SECONDS = 8.0
FADE_SECONDS = 0.4
#: A glide's ease-out length; a step never waits for the arrow to land.
GLIDE_SECONDS = 0.7
#: How often and how many times the helper checks that a hidden panel is
#: off screen before it answers; 30 x 0.05 s stays inside maxd's 2 s wait.
HIDE_CHECK_SECONDS = 0.05
HIDE_CHECKS = 30

#: The arrow's gradient, top to tail, and where the middle stop sits.
GRADIENT = ((0.498, 0.753, 1.0), (0.184, 0.435, 0.871), (0.118, 0.310, 0.722))
GRADIENT_MID = 0.55
RIM_POINTS = 1.6
#: The halo's diameter and its breathing period, idle and moving.
HALO_POINTS = 52.0
BREATHE_SECONDS = 2.4
BREATHE_MOVING_SECONDS = 1.1
#: The thinking rock: degrees either side, one full swing.
ROCK_DEGREES = (-9.0, 7.0)
ROCK_SECONDS = 0.9
#: The click ring: scale from/to and duration.
RING_SCALE = (0.4, 3.4)
RING_SECONDS = 0.6
RING_RADIUS = 14.0
#: Comet trail dots behind a glide, and how far behind each lags.
TRAIL_DOTS = 8
TRAIL_LAG_SECONDS = 0.035
#: The label pill beside the arrow's tail.
LABEL_ROOM = 280.0
LABEL_HEIGHT = 22.0
LABEL_FONT = 12.0
LABEL_PAD = 9.0
LABEL_GAP_X = 18.0
LABEL_GAP_Y = 20.0
#: Arrow outline scale against the Mac's own arrow.
ARROW_SCALE = 1.6


def arrow(scale: float = ARROW_SCALE) -> tuple[tuple[float, float], ...]:
    """The arrow's outline from its tip, y down, ``scale`` times the
    size of the Mac's own."""
    shape = (
        (0.0, 0.0),
        (0.0, 17.0),
        (4.2, 13.2),
        (7.0, 19.6),
        (9.8, 18.4),
        (7.0, 12.0),
        (12.6, 12.0),
    )
    return tuple((x * scale, y * scale) for x, y in shape)


def label_flips(x: float, width: float, screen_right: float) -> bool:
    """Whether a label of ``width`` stands left of a tip at ``x``: on
    its right it would pass the screen's right edge."""
    return x + LABEL_GAP_X + width > screen_right


def curve_control(start: tuple[float, float], end: tuple[float, float]) -> tuple[float, float]:
    """The quadratic glide's control point: the midpoint lifted
    perpendicular to the travel by a fifth of the distance, capped, so
    the arrow arcs instead of sliding in a straight line."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    distance = math.hypot(dx, dy)
    if distance == 0:
        return end
    lift = min(distance * 0.2, 90.0)
    return (
        (start[0] + end[0]) / 2 - dy / distance * lift,
        (start[1] + end[1]) / 2 + dx / distance * lift,
    )
