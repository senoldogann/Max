"""How many pages a PDF has, without a PDF library.

A page dictionary says ``/Type /Page``; the page tree's node says
``/Type /Pages``. Most PDFs keep those dictionaries in plain text, and the
ones that compress them into object streams are read back with zlib. A file
whose pages cannot be found this way is refused rather than sent on.
"""

import re
import zlib
from collections.abc import Iterator

from maxd.attachments.sniff import PDF_SIGNATURE, UnsupportedAttachment

#: A page dictionary, never the page tree's ``/Pages`` node.
_PAGE = re.compile(rb"/Type\s*/Page(?![A-Za-z])")

#: The start of a stream's data, after the keyword and its line ending.
_STREAM = re.compile(rb"stream\r?\n")

#: How far before ``stream`` a dictionary may start.
_DICTIONARY_LOOKBACK = 512


def pdf_page_count(data: bytes) -> int:
    """The number of pages ``data`` holds; raises when it is not a PDF.

    A file that is not a PDF is refused here, and so is one whose page
    dictionaries are hidden in a way this scan cannot read: sending a
    file whose size cannot be checked would make the page limit a
    promise nobody keeps.
    """
    if not data.startswith(PDF_SIGNATURE):
        raise UnsupportedAttachment("This file is not a PDF.")
    pages = len(_PAGE.findall(data))
    for inflated in _object_streams(data):
        pages += len(_PAGE.findall(inflated))
    if pages == 0:
        raise UnsupportedAttachment("This PDF has no readable pages.")
    return pages


def _object_streams(data: bytes) -> Iterator[bytes]:
    """The inflated text of every ``/ObjStm`` stream, which holds compressed objects."""
    for stream in _STREAM.finditer(data):
        header = data[max(0, stream.start() - _DICTIONARY_LOOKBACK) : stream.start()]
        if b"/ObjStm" not in header:
            continue
        decompressor = zlib.decompressobj()
        try:
            inflated = decompressor.decompress(data[stream.end() :])
        except zlib.error:
            continue
        yield inflated
