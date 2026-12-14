"""Vision reads only the already-redacted, in-memory screenshot."""

# pyright: reportAny=false, reportExplicitAny=false
import io
from importlib import import_module
from typing import Any

from PIL import Image

from maxd.desktop.service import DesktopError
from maxd.desktop.sight import MAX_OCR_LINES, TextLine, ocr_frame
from maxd.desktop.view.nodes import Frame

_MIN_CONFIDENCE = 0.3


def _recognize(picture: Image.Image) -> list[Any]:
    quartz = import_module("Quartz")
    foundation = import_module("Foundation")
    vision = import_module("Vision")
    buffer = io.BytesIO()
    picture.save(buffer, "PNG")
    content = buffer.getvalue()
    data = foundation.NSData.dataWithBytes_length_(content, len(content))
    source = quartz.CGImageSourceCreateWithData(data, None)
    if source is None or (image := quartz.CGImageSourceCreateImageAtIndex(source, 0, None)) is None:
        raise DesktopError("Text recognition could not open the screenshot.")
    request = vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(vision.VNRequestTextRecognitionLevelAccurate)
    request.setUsesLanguageCorrection_(False)
    request.setAutomaticallyDetectsLanguage_(True)
    handler = vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, {})
    done, _ = handler.performRequests_error_([request], None)
    if not done:
        raise DesktopError("The Mac could not recognize text in this screenshot.")
    return list(request.results() or ())


def read_lines(picture: Image.Image) -> tuple[TextLine, ...]:
    try:
        lines = _lines(_recognize(picture), picture.size)
    except Exception:
        # Never pass platform exception details, which may contain screen text.
        raise DesktopError("Text recognition was unavailable.") from None
    return tuple(
        sorted(lines, key=lambda line: (round(line.frame.y / 8), line.frame.x))[:MAX_OCR_LINES]
    )


def _lines(results: list[Any], size: tuple[int, int]) -> list[TextLine]:
    lines: list[TextLine] = []
    for observation in results:
        candidates = observation.topCandidates_(1)
        if not candidates or float(candidates[0].confidence()) < _MIN_CONFIDENCE:
            continue
        text = " ".join(str(candidates[0].string()).split())[:400]
        raw = observation.boundingBox()
        box = Frame(
            float(raw.origin.x), float(raw.origin.y), float(raw.size.width), float(raw.size.height)
        )
        if text and (frame := ocr_frame(box, *size)) is not None:
            lines.append(TextLine(text, frame))
    return lines
