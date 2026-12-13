"""An image's dimensions and the metadata strip that keeps a location private.

No image decoder runs in the engine: a JPEG's metadata lives in APP1 (Exif,
which carries GPS, and XMP), APP13 (IPTC/Photoshop) and COM segments, and a
PNG's in its ``eXIf`` and text chunks. Rewriting the file without those
segments removes every byte that could describe where the photo was taken,
and leaves the compressed pixels untouched. The client does the same before
it uploads; the engine repeats it because it is the authority.
"""

from maxd.attachments.sniff import JPEG_SIGNATURE, PNG_SIGNATURE, UnsupportedAttachment

#: JPEG segments that carry metadata: APP1 (Exif, XMP), APP13 (IPTC), COM.
_JPEG_METADATA = frozenset({0xE1, 0xED, 0xFE})

#: Markers that stand alone, with no length field.
_JPEG_STANDALONE = frozenset({0x01, 0xD8, 0xD9})

#: JPEG frame headers, whose payload starts with precision, height and width.
_JPEG_FRAME = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7} | {0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)

#: PNG chunks that carry metadata; every other chunk is copied as it came.
_PNG_METADATA = frozenset({b"eXIf", b"tEXt", b"iTXt", b"zTXt", b"tIME"})


def image_size(data: bytes) -> tuple[int, int]:
    """The image's ``(width, height)`` in pixels; raises when it is neither type."""
    if data.startswith(JPEG_SIGNATURE):
        return _jpeg_size(data)
    if data.startswith(PNG_SIGNATURE):
        return _png_size(data)
    raise UnsupportedAttachment("This image type is not supported.")


def strip_metadata(data: bytes) -> bytes:
    """``data`` without its metadata segments; raises when it is neither type.

    The pixels are not re-encoded, so nothing is lost and no decoder runs.
    """
    if data.startswith(JPEG_SIGNATURE):
        return _jpeg_without_metadata(data)
    if data.startswith(PNG_SIGNATURE):
        return _png_without_metadata(data)
    raise UnsupportedAttachment("This image type is not supported.")


def _be16(raw: bytes) -> int:
    return int.from_bytes(raw, "big")


def _jpeg_segments(data: bytes) -> list[tuple[int, int, int]]:
    """Every segment as ``(marker, start, next index)``, scans included.

    A start-of-scan's range covers the entropy-coded data that follows it,
    up to the next real marker, so the ranges are contiguous.
    """
    segments: list[tuple[int, int, int]] = []
    index = 2
    while index + 1 < len(data):
        if data[index] != 0xFF:
            raise UnsupportedAttachment("The JPEG is malformed.")
        marker = data[index + 1]
        if marker == 0xFF:
            index += 1
            continue
        if marker in _JPEG_STANDALONE:
            segments.append((marker, index, index + 2))
            index += 2
            continue
        if index + 4 > len(data):
            break
        length = _be16(data[index + 2 : index + 4])
        end = index + 2 + length
        if length < 2 or end > len(data):
            raise UnsupportedAttachment("The JPEG is malformed.")
        following = _scan_end(data, end) if marker == 0xDA else end
        segments.append((marker, index, following))
        if marker == 0xD9:
            break
        index = following
    return segments


def _scan_end(data: bytes, index: int) -> int:
    """The next marker after entropy-coded data, or the end of the file."""
    while index + 1 < len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        following = data[index + 1]
        if following == 0x00 or 0xD0 <= following <= 0xD7 or following == 0xFF:
            index += 2 if following != 0xFF else 1
            continue
        return index
    return len(data)


def _jpeg_size(data: bytes) -> tuple[int, int]:
    for marker, start, _ in _jpeg_segments(data):
        if marker in _JPEG_FRAME and start + 9 <= len(data):
            return _be16(data[start + 7 : start + 9]), _be16(data[start + 5 : start + 7])
    raise UnsupportedAttachment("The JPEG holds no frame header.")


def _jpeg_without_metadata(data: bytes) -> bytes:
    kept = bytearray(data[:2])
    index = 2
    for marker, start, following in _jpeg_segments(data):
        if start != index:
            break
        if marker not in _JPEG_METADATA:
            kept += data[index:following]
        index = following
        if marker == 0xD9:
            break
    kept += data[index:]
    return bytes(kept)


def _png_chunks(data: bytes) -> list[tuple[bytes, int, int, int]]:
    """Every chunk as ``(type, start, data start, next index)``."""
    chunks: list[tuple[bytes, int, int, int]] = []
    index = len(PNG_SIGNATURE)
    while index + 8 <= len(data):
        length = int.from_bytes(data[index : index + 4], "big")
        kind = data[index + 4 : index + 8]
        end = index + 12 + length
        if end > len(data):
            raise UnsupportedAttachment("The PNG is malformed.")
        chunks.append((kind, index, index + 8, end))
        index = end
        if kind == b"IEND":
            break
    return chunks


def _png_size(data: bytes) -> tuple[int, int]:
    for kind, _start, body, _end in _png_chunks(data):
        if kind == b"IHDR" and body + 8 <= len(data):
            width = int.from_bytes(data[body : body + 4], "big")
            height = int.from_bytes(data[body + 4 : body + 8], "big")
            return width, height
    raise UnsupportedAttachment("The PNG holds no header.")


def _png_without_metadata(data: bytes) -> bytes:
    kept = bytearray(PNG_SIGNATURE)
    index = len(PNG_SIGNATURE)
    for kind, start, _body, end in _png_chunks(data):
        if kind not in _PNG_METADATA:
            kept += data[start:end]
        index = end
        if kind == b"IEND":
            break
    kept += data[index:]
    return bytes(kept)
