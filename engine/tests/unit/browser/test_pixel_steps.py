"""Unit tests for click_at/drag_at step validation."""

import math

import pytest

from maxd.browser.driver import Step
from maxd.browser.driver.act import validate_steps


def test_pixel_steps_accept_viewport_coordinates() -> None:
    validate_steps([Step(action="click_at", x=10.5, y=20)])
    validate_steps([Step(action="drag_at", x=0, y=0, to_x=100, to_y=50.25)])


@pytest.mark.parametrize(
    "step",
    [
        Step(action="click_at"),
        Step(action="click_at", x=10),
        Step(action="click_at", y=10),
        Step(action="drag_at", x=10, y=10),
        Step(action="drag_at", x=10, y=10, to_x=20),
        Step(action="click_at", x=-1, y=10),
        Step(action="drag_at", x=10, y=10, to_x=20, to_y=-0.5),
        Step(action="click_at", x=math.inf, y=10),
        Step(action="click_at", x=math.nan, y=10),
    ],
)
def test_pixel_steps_reject_missing_or_bad_coordinates(step: Step) -> None:
    with pytest.raises(ValueError, match=r"click_at|drag_at|coordinates"):
        validate_steps([step])
