"""Byte-level fixtures for attachments: a JPEG, a PNG, a PDF and a video.

No image or PDF library runs in the engine, so the tests build the smallest
files that carry what the engine reads: a frame header, metadata segments, a
page tree, an ``ftyp`` box. Each builder returns bytes, and the metadata
builders make the segments a strip has to remove.
"""

import zlib


def jpeg_segment(marker: int, payload: bytes) -> bytes:
    return bytes((0xFF, marker)) + (len(payload) + 2).to_bytes(2, "big") + payload


def jpeg(width: int, height: int, metadata: bool) -> bytes:
    """A baseline JPEG of ``width`` x ``height``, with Exif/GPS, IPTC and a comment
    when ``metadata`` is set. The image data is three bytes; nothing decodes it."""
    parts: list[bytes] = [b"\xff\xd8"]
    parts.append(jpeg_segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"))
    if metadata:
        # APP1 Exif: the "Exif\0\0" header, then a GPS IFD pointer's worth of bytes.
        parts.append(jpeg_segment(0xE1, b"Exif\x00\x00GPS SECRET 41.0082N 28.9784E"))
        parts.append(jpeg_segment(0xED, b"Photoshop 3.0\x00PRIVATE IPTC"))
        parts.append(jpeg_segment(0xFE, b"PRIVATE COMMENT"))
    frame = b"\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\x01\x01\x11\x00"
    parts.append(jpeg_segment(0xC0, frame))
    parts.append(jpeg_segment(0xDA, b"\x01\x01\x00\x00\x3f\x00"))
    parts.append(b"\x00\x11\x22\x33")
    parts.append(b"\xff\xd9")
    return b"".join(parts)


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        len(payload).to_bytes(4, "big")
        + kind
        + payload
        + zlib.crc32(kind + payload).to_bytes(4, "big")
    )


def png(width: int, height: int, metadata: bool) -> bytes:
    """A PNG of ``width`` x ``height``, with Exif and text chunks when ``metadata`` is set."""
    header = width.to_bytes(4, "big") + height.to_bytes(4, "big") + bytes((8, 6, 0, 0, 0))
    parts = [b"\x89PNG\r\n\x1a\n", png_chunk(b"IHDR", header)]
    if metadata:
        parts.append(png_chunk(b"eXIf", b"MM\x00*GPS SECRET"))
        parts.append(png_chunk(b"tEXt", b"Comment\x00PRIVATE TEXT"))
        parts.append(png_chunk(b"iTXt", b"Author\x00\x00\x00\x00\x00Owner"))
    parts.append(png_chunk(b"IDAT", zlib.compress(b"\x00\x00\x00")))
    parts.append(png_chunk(b"IEND", b""))
    return b"".join(parts)


def pdf(pages: int) -> bytes:
    """A PDF whose page dictionaries are plain objects, one per page."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count %d /Kids [] >>" % pages,
    ]
    objects.extend(b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R >>" for _ in range(pages))
    body = bytearray(b"%PDF-1.4\n")
    for number, payload in enumerate(objects, start=1):
        body += b"%d 0 obj\n" % number + payload + b"\nendobj\n"
    body += b"trailer\n<< /Root 1 0 R /Size %d >>\n%%%%EOF\n" % (len(objects) + 1)
    return bytes(body)


def compressed_pdf(pages: int) -> bytes:
    """A PDF whose page dictionaries hide inside a Flate-compressed object stream."""
    hidden = b" ".join(b"<< /Type /Page /Parent 2 0 R >>" for _ in range(pages))
    stream = zlib.compress(hidden)
    body = bytearray(b"%PDF-1.5\n")
    body += b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
    body += b"2 0 obj\n<< /Type /Pages /Count %d /Kids [] >>\nendobj\n" % pages
    body += b"3 0 obj\n<< /Type /ObjStm /N %d /First 0 /Filter /FlateDecode >>\n" % pages
    body += b"stream\n" + stream + b"\nendstream\nendobj\n"
    body += b"trailer\n<< /Root 1 0 R /Size 4 >>\n%%EOF\n"
    return bytes(body)


def text_file(content: str) -> bytes:
    return content.encode("utf-8")


def progressive_jpeg(width: int, height: int) -> bytes:
    """A two-scan JPEG with an Exif segment *between* the scans.

    Progressive files interleave scans and markers; metadata that appears
    after the first start-of-scan still has to go.
    """
    parts: list[bytes] = [b"\xff\xd8"]
    parts.append(jpeg_segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"))
    frame = b"\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\x01\x01\x11\x00"
    parts.append(jpeg_segment(0xC2, frame))
    parts.append(jpeg_segment(0xDA, b"\x01\x01\x00\x00\x3f\x00"))
    parts.append(b"\x00\x11\x22")
    parts.append(jpeg_segment(0xE1, b"Exif\x00\x00GPS SECRET 41.0082N"))
    parts.append(jpeg_segment(0xDA, b"\x01\x01\x00\x00\x3f\x00"))
    parts.append(b"\x33\x44\x55")
    parts.append(b"\xff\xd9")
    return b"".join(parts)


def video(major: bytes = b"isom", compatible: tuple[bytes, ...] = (b"isom", b"avc1")) -> bytes:
    """The smallest ISO-BMFF file the sniff accepts: an ftyp box, then mdat.

    Nothing decodes it; the engine reads the brands and stores the bytes.
    """
    brands = major + (512).to_bytes(4, "big") + b"".join(compatible)
    ftyp = (len(brands) + 8).to_bytes(4, "big") + b"ftyp" + brands
    return ftyp + (16).to_bytes(4, "big") + b"mdat" + b"\x00" * 8
