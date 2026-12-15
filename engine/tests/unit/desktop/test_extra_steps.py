"""Task 610: extra desktop steps only name issued refs and bounded inputs."""

import asyncio
import re
from time import monotonic
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from maxd.desktop.input import Step
from maxd.desktop.service import DesktopError, DesktopService, Snapshot
from maxd.desktop.verify_text import visible_text_matches
from maxd.desktop.view import AxNode, Frame


@pytest.mark.parametrize(
    "arguments",
    [
        {"action": "double_click", "ref": "a1"},
        {"action": "right_click", "ref": "a1"},
        {"action": "right_click", "ref": "a1", "option": "Open"},
        {"action": "hover", "ref": "a1"},
        {"action": "drag", "ref": "a1", "to_ref": "a2"},
        {"action": "set_value", "ref": "a1", "text": "fixture"},
        {"action": "click", "ref": "a1", "modifiers": ["shift", "cmd"]},
        {"action": "wait", "seconds": 0.25},
        {"action": "expect_text", "text": "exact heading"},
    ],
)
def test_new_step_shapes(arguments: dict[str, object]) -> None:
    assert Step.model_validate(arguments).action == arguments["action"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"action": "double_click"},
        {"action": "hover", "x": 17, "y": 45},
        {"action": "drag", "ref": "a1", "to_ref": "a1"},
        {"action": "drag", "ref": "a1"},
        {"action": "drag", "ref": "a1", "to_ref": "x2"},
        {"action": "click", "ref": "a1", "modifiers": ["shift", "shift"]},
        {"action": "click", "ref": "a1", "modifiers": []},
        {"action": "wait", "seconds": 2.001},
        {"action": "wait", "seconds": 0},
        {"action": "wait", "seconds": True},
        {"action": "expect_text", "text": "   "},
        {"action": "right_click", "ref": "a1", "option": "Copy\nName"},
    ],
)
def test_wrong_or_ambiguous_shape_refused(arguments: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Step.model_validate(arguments)


def test_expect_text_is_exact_and_ignores_offscreen_and_secure_controls() -> None:
    window = AxNode(
        "AXWindow",
        1,
        frame=Frame(0, 0, 10, 10),
        children=(
            AxNode("AXHeading", 2, title="one  two", frame=Frame(0, 0, 8, 8)),
            AxNode(
                "AXTextField",
                3,
                subrole="AXSecureTextField",
                value="hidden",
                frame=Frame(0, 0, 8, 8),
            ),
            AxNode("AXHeading", 4, title="offscreen", frame=Frame(30, 30, 9, 9)),
        ),
    )
    assert visible_text_matches(window, "one two")
    for needle in ("one", "hidden", "offscreen"):
        assert not visible_text_matches(window, needle)


def test_drag_takes_both_refs_from_the_current_run() -> None:
    async def scenario() -> None:
        root = AxNode(
            "AXWindow",
            1,
            children=(
                AxNode("AXButton", 2, title="Origin"),
                AxNode("AXButton", 3, title="Destination"),
            ),
        )
        driver = Mock()
        driver.read.return_value = Snapshot("com.fixture.App", 42, root, False)
        service = DesktopService(driver, monotonic)
        try:
            view = await service.look("com.fixture.App", "first", str)
            origin, destination = re.findall(r"\[(a\d+)\] button", view)
            step = Step(action="drag", ref=origin, to_ref=destination)
            assert service.resolve(step, "first").destination is not None
            with pytest.raises(DesktopError, match="latest desktop view"):
                service.resolve(step, "second")
            step = Step(action="drag", ref=origin, to_ref="a999")
            with pytest.raises(DesktopError, match="latest desktop view"):
                service.resolve(step, "first")
        finally:
            await service.close()

    asyncio.run(scenario())
