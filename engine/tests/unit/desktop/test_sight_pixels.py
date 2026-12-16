"""Task 606: mask pixels before model bytes or the text adapter can see them."""

import io

import pytest
from PIL import Image

from maxd.desktop.errors import DesktopError
from maxd.desktop.sight import MAX_EDGE, TextLine
from maxd.desktop.sight_pixels import picture_from_pixels
from maxd.desktop.view.nodes import Frame

_AREA = Frame(20, 40, 80, 40)
_MASK = Frame(35, 55, 10, 10)


def test_mask_is_applied_before_ocr_and_jpeg_without_touching_the_source() -> None:
    with Image.new("RGB", (160, 80), "white") as source:
        called = False

        def read(safe: Image.Image) -> tuple[TextLine, ...]:
            nonlocal called
            called = True
            assert safe.getpixel((40, 40)) == (0, 0, 0)
            assert safe.getpixel((140, 70)) == (255, 255, 255)
            return (TextLine("Fixture text", Frame(130, 65, 20, 10)),)

        picture = picture_from_pixels(source, _AREA, [_MASK], read)
        assert called
        assert picture.ocr_available
        assert [line.text for line in picture.lines] == ["Fixture text"]
        assert source.getpixel((40, 40)) == (255, 255, 255)
        with Image.open(io.BytesIO(picture.jpeg)) as output:
            assert output.getpixel((40, 40)) == (0, 0, 0)


@pytest.mark.parametrize(
    ("area", "masks"),
    [
        (Frame(20, 40, 0, 40), []),
        (_AREA, [Frame(float("nan"), 55, 10, 10)]),
        (_AREA, [Frame(35, 55, 0, 10)]),
    ],
)
def test_invalid_capture_or_mask_geometry_refuses_before_ocr(
    area: Frame, masks: list[Frame]
) -> None:
    with Image.new("RGB", (160, 80), "white") as source:

        def read(_: Image.Image) -> tuple[TextLine, ...]:
            pytest.fail("invalid capture must not reach recognition")

        with pytest.raises(DesktopError, match="screen bounds"):
            picture_from_pixels(source, area, masks, read)


def test_absent_or_failed_ocr_still_returns_only_masked_pixels() -> None:
    with Image.new("RGB", (160, 80), "white") as source:

        def unavailable(_: Image.Image) -> tuple[TextLine, ...]:
            raise DesktopError("Fixture recognizer failed.")

        for reader in (None, unavailable):
            picture = picture_from_pixels(source, _AREA, [_MASK], reader)
            assert not picture.ocr_available
            assert picture.lines == ()
            with Image.open(io.BytesIO(picture.jpeg)) as output:
                assert output.getpixel((40, 40)) == (0, 0, 0)


def test_oversize_source_is_refused_before_conversion() -> None:
    with (
        Image.new("RGB", (MAX_EDGE + 1, 16), "white") as source,
        pytest.raises(DesktopError, match="unexpected screenshot size"),
    ):
        picture_from_pixels(source, _AREA, [], None)


def test_native_recognizer_failure_is_reported_without_platform_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maxd.desktop.sight_ocr import read_lines

    def fail(_: Image.Image) -> list[object]:
        raise RuntimeError("private fixture text")

    monkeypatch.setattr("maxd.desktop.sight_ocr._recognize", fail)
    with (
        Image.new("RGB", (160, 80), "white") as already_redacted,
        pytest.raises(DesktopError, match=r"^Text recognition was unavailable\.$"),
    ):
        read_lines(already_redacted)
