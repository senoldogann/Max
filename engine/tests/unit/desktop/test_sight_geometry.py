"""Task 606: classify sparse desktop windows and bound picture metadata."""

import pytest

from maxd.desktop.sight import (
    Picture,
    TextLine,
    blocked_bundle,
    has_protected_surface,
    ocr_frame,
    picture_text,
    pixel_mask,
    pixel_size,
    useful_text_count,
)
from maxd.desktop.view.nodes import SECURE_SUBROLE, AxNode, Frame
from maxd.desktop.window_root import APP_ROOT_KEY


def test_only_unique_visible_text_in_the_focused_window_counts() -> None:
    frame = Frame(20, 40, 100, 80)
    dialog = AxNode("AXWindow", 20, children=(AxNode("AXStaticText", 21, title="Dialog"),))
    focus = AxNode(
        "AXWindow",
        1,
        frame=frame,
        children=(
            AxNode("AXStaticText", 2, title="Title", frame=frame),
            AxNode("AXHeading", 3, value="  Title  ", frame=frame),
            AxNode("AXTextArea", 4, title="Offscreen", frame=Frame(0, 0, 10, 10)),
            AxNode("AXTextField", 5, subrole=SECURE_SUBROLE, title="Secure field", frame=frame),
            AxNode("AXButton", 6, title="Button", frame=frame),
            AxNode("AXStaticText", 7, description="A second line", frame=frame),
        ),
    )
    root = AxNode("AXApplication", APP_ROOT_KEY, children=(dialog, focus))
    assert useful_text_count(root) == 2
    assert has_protected_surface(root)
    assert not has_protected_surface(dialog)


@pytest.mark.parametrize("bundle", [None, "DEV.SENOLDOGAN.MAX", "com.apple.Passwords"])
def test_missing_or_protected_app_identity_is_blocked(bundle: str | None) -> None:
    assert blocked_bundle(bundle)
    assert not blocked_bundle("example.fixture")


def test_ocr_and_mask_share_top_left_image_coordinates() -> None:
    assert ocr_frame(Frame(0.25, 0.5, 0.5, 0.25), 800, 400) == Frame(200, 100, 400, 100)
    assert ocr_frame(Frame(float("nan"), 0, 1, 1), 800, 400) is None
    assert pixel_size(Frame(0, 0, 2400, 1600), 2) == (1600, 1067)
    area = Frame(20, 40, 80, 40)
    assert pixel_mask(area, Frame(35, 55, 10, 10), (160, 80)) == (29, 29, 51, 51)
    assert pixel_mask(area, Frame(120, 55, 10, 10), (160, 80)) is None


def test_picture_metadata_reports_unavailable_and_bounds_the_text() -> None:
    frame = Frame(10, 20, 320, 240)
    line = TextLine("Fixture text", Frame(0, 0, 20, 20))
    available = Picture(b"", frame, 320, 240, (line,) * 100)
    assert picture_text(available).count('"text":"Fixture text"') == 60
    unavailable = Picture(b"", frame, 320, 240, ocr_available=False)
    assert picture_text(unavailable).endswith("Text recognition was unavailable.")
