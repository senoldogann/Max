"""An image's dimensions and the metadata strip that keeps a location private.

No image decoder runs here (the only pixel decode in the engine is the
library thumbnail, ``maxd.attachments.thumbnails``). The strip is a
whitelist: the file is
rewritten with only the segments that describe the pixels, and everything
else goes, whatever it is called. For a JPEG that keeps JFIF, an ICC colour
profile, Adobe's colour transform, the tables, the frame, the scans and the
end marker; Exif, XMP, IPTC, MPF, C2PA/JUMBF, vendor segments, comments and
every byte after the end marker (an appended second JPEG, a motion-photo
video) are dropped. For a PNG it keeps the critical chunks, colour and
transparency chunks, and the APNG frame chunks, and stops at ``IEND``. The
compressed pixels are untouched. The client strips before it uploads; the
engine repeats it because it is the authority.

EXIF orientation goes with the Exif segment, so a client must bake the
rotation into the pixels before it uploads.
"""

from maxd.attachments.sniff import JPEG_SIGNATURE, PNG_SIGNATURE, UnsupportedAttachment

#: JPEG segments kept whatever they hold: Huffman and arithmetic tables, the
#: quantisation tables, the restart interval, a scan, the line count and the
#: end of the image.
_JPEG_TABLES = frozenset({0xC4, 0xCC, 0xDB, 0xDD, 0xDA, 0xDC, 0xD9})

#: Application segments kept only with the identifier that makes them pixel
#: data: APP0 JFIF, APP2 ICC profile, APP14 Adobe colour transform.
_JPEG_APP_IDENTIFIERS: dict[int, bytes] = {
    0xE0: b"JFIF\x00",
    0xE2: b"ICC_PROFILE\x00",
    0xEE: b"Adobe",
}

#: The longest identifier above, read from a segment's payload.
_JPEG_IDENTIFIER_BYTES = 12

#: The end of a JPEG's image.
_JPEG_EOI = 0xD9

#: Markers that stand alone, with no length field.
_JPEG_STANDALONE = frozenset({0x01, 0xD8, 0xD9})

#: JPEG frame headers, whose payload starts with precision, height and width.
_JPEG_FRAME = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7} | {0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)

#: PNG chunks kept: the critical ones, colour and transparency, and the APNG
#: frame chunks. Every other chunk is dropped, metadata or not.
_PNG_KEPT = frozenset(
    {b"IHDR", b"PLTE", b"IDAT", b"IEND"}
    | {b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT", b"bKGD", b"pHYs"}
    | {b"acTL", b"fcTL", b"fdAT"}
)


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
    up to the next real marker, so the ranges are contiguous. The walk ends
    at the first end-of-image marker; what follows it is never read.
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
            if marker == _JPEG_EOI:
                break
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


def _jpeg_keeps(marker: int, payload: bytes) -> bool:
    """Whether a segment describes the pixels; ``payload`` is its first bytes."""
    if marker in _JPEG_TABLES or marker in _JPEG_FRAME:
        return True
    identifier = _JPEG_APP_IDENTIFIERS.get(marker)
    return identifier is not None and payload.startswith(identifier)


def _jpeg_without_metadata(data: bytes) -> bytes:
    """The start marker and every kept segment up to the first end marker.

    A walk that does not reach the end marker is refused: copying an unread
    tail would copy whatever it holds.
    """
    segments = _jpeg_segments(data)
    if not segments or segments[-1][0] != _JPEG_EOI:
        raise UnsupportedAttachment("The JPEG is malformed.")
    kept = bytearray(data[:2])
    for marker, start, following in segments:
        payload = data[start + 4 : start + 4 + _JPEG_IDENTIFIER_BYTES]
        if _jpeg_keeps(marker, payload):
            kept += data[start:following]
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
    """The signature and every kept chunk up to ``IEND``; nothing after it.

    A file without ``IEND`` is refused rather than copied to its end.
    """
    chunks = _png_chunks(data)
    if not chunks or chunks[-1][0] != b"IEND":
        raise UnsupportedAttachment("The PNG is malformed.")
    kept = bytearray(PNG_SIGNATURE)
    for kind, start, _body, end in chunks:
        if kind in _PNG_KEPT:
            kept += data[start:end]
    return bytes(kept)
