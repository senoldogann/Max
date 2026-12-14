"""Task 606: bound visual output, and redact before the model or OCR sees it."""

import io
from types import SimpleNamespace

import pytest
from PIL import Image

from maxd.desktop.service import DesktopError, Snapshot
from maxd.desktop.sight import TextLine, ocr_frame, pixel_size
from maxd.desktop.sight_native import _one_window  # pyright: ignore[reportPrivateUsage]
from maxd.desktop.sight_pixels import picture_from_pixels
from maxd.desktop.view.nodes import AxNode, Frame


def test_picture_redacts_before_ocr_and_jpeg_encoding() -> None:
    image = Image.new("RGB", (160, 80), (255, 255, 255))
    area = Frame(20, 40, 80, 40)
    seen: list[tuple[int, ...] | int | float | None] = []

    def ocr(redacted: Image.Image) -> tuple[TextLine, ...]:
        seen.append(redacted.getpixel((40, 40)))
        seen.append(redacted.getpixel((140, 70)))
        return ()

    picture = picture_from_pixels(image, area, [Frame(35, 55, 10, 10)], ocr)
    assert seen == [(0, 0, 0), (255, 255, 255)]
    assert image.getpixel((40, 40)) == (255, 255, 255)
    assert picture.jpeg.startswith(b"\xff\xd8")
    with Image.open(io.BytesIO(picture.jpeg)) as output:
        assert output.getpixel((40, 40)) == (0, 0, 0)


def test_vision_box_is_flipped_to_image_origin_and_screenshot_size_is_bounded() -> None:
    assert ocr_frame(Frame(0.25, 0.5, 0.5, 0.25), 800, 400) == Frame(200, 100, 400, 100)
    assert pixel_size(Frame(0, 0, 2400, 1600), 2) == (1600, 1067)
    assert pixel_size(Frame(0, 0, 400, 200), 2) == (800, 400)


def test_window_identity_rejects_an_ambiguous_match_and_other_app() -> None:
    """Same size and title are not enough to capture an unrelated window."""
    area = Frame(10, 20, 300, 240)
    snapshot = Snapshot("fixture.app", 7, AxNode("AXWindow", 42, frame=area), False)

    def candidate(pid: int, title: str, *, visible: bool = True) -> object:
        return SimpleNamespace(
            owningApplication=lambda: SimpleNamespace(
                processID=lambda: pid, bundleIdentifier=lambda: "fixture.app"
            ),
            frame=lambda: SimpleNamespace(
                origin=SimpleNamespace(x=area.x, y=area.y),
                size=SimpleNamespace(width=area.width, height=area.height),
            ),
            title=lambda: title,
            isOnScreen=lambda: visible,
        )

    fixture = candidate(7, "Fixture")
    other = candidate(9, "Fixture")
    hidden = candidate(7, "Fixture", visible=False)
    duplicate = candidate(7, "Other window")
    assert _one_window([other, hidden, fixture, duplicate], snapshot, area, "Fixture") is fixture
    with pytest.raises(DesktopError, match="could not be matched"):
        _one_window([fixture, duplicate], snapshot, area, "")
    with pytest.raises(DesktopError, match="could not be matched"):
        _one_window([other, hidden], snapshot, area, "Fixture")
    with pytest.raises(DesktopError, match="could not be matched"):
        _one_window([duplicate], snapshot, area, "Fixture")
