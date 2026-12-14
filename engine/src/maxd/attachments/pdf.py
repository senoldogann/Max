"""How many pages a PDF has, without a PDF library.

A page dictionary says ``/Type /Page``; the page tree's node says
``/Type /Pages``. Most PDFs keep those dictionaries in plain text, and the
ones that compress them into object streams are read back with zlib. A file
whose pages cannot be found this way is refused rather than sent on.

The count is a guard, not a parser: what it guarantees is only the number
of readable page dictionaries, in plain text and in Flate object streams.
It is approximate in three known ways. An incrementally updated PDF that
rewrites its page objects counts each rewritten page again, so a signed
or annotated file can be refused as too long. A name written with ``#``
escapes (``/P#61ge``) is not counted. And page dictionaries inside an
object stream with a filter other than Flate are not counted either, so
a file with some readable pages and the rest hidden that way counts
fewer pages than it holds and the page limit is enforced against the
readable count, not the true one.

The scan is bounded for a hostile file: it reads the file once, examines at
most :data:`MAX_OBJECT_STREAMS` object streams, and inflates through a view
of the file in small chunks against :data:`MAX_INFLATE_WORK`. A file that
needs more than that is refused.
"""

import re
import zlib

from maxd.attachments.sniff import PDF_SIGNATURE, UnsupportedAttachment

#: The object streams one file may hold before it is refused.
MAX_OBJECT_STREAMS = 1000

#: The compressed bytes read plus the bytes inflated, over every object
#: stream of one file, before it is refused.
MAX_INFLATE_WORK = 32 * 1024 * 1024

#: How much compressed input one inflate step reads.
_INFLATE_CHUNK = 64 * 1024

#: A page dictionary, never the page tree's ``/Pages`` node.
_PAGE = re.compile(rb"/Type\s*/Page(?![A-Za-z])")

#: The start of a stream's data, after the keyword and its line ending;
#: ``endstream`` is not a start.
_STREAM = re.compile(rb"(?<![A-Za-z])stream\r?\n")

#: How far before ``stream`` a dictionary may start.
_DICTIONARY_LOOKBACK = 512

_TOO_COMPLEX = "This PDF is too complex to check its page count."


def pdf_page_count(data: bytes) -> int:
    """The number of pages ``data`` holds; raises when it is not a PDF.

    A file that is not a PDF is refused here, and so is one with no
    readable page dictionary at all: sending a file whose size cannot
    be checked at all would make the page limit a promise nobody
    keeps. Pages hidden from the scan (a non-Flate object stream, a
    ``#``-escaped name) are simply not counted, as the module docstring
    says; the count is of readable page dictionaries, no more.
    """
    if not data.startswith(PDF_SIGNATURE):
        raise UnsupportedAttachment("This file is not a PDF.")
    pages = len(_PAGE.findall(data)) + _object_stream_pages(data)
    if pages == 0:
        raise UnsupportedAttachment("This PDF has no readable pages.")
    return pages


def _object_stream_pages(data: bytes) -> int:
    """The page dictionaries inside every ``/ObjStm`` stream, which holds compressed objects."""
    view = memoryview(data)
    remaining = MAX_INFLATE_WORK
    streams = 0
    pages = 0
    for stream in _STREAM.finditer(data):
        header = data[max(0, stream.start() - _DICTIONARY_LOOKBACK) : stream.start()]
        if b"/ObjStm" not in header:
            continue
        streams += 1
        if streams > MAX_OBJECT_STREAMS:
            raise UnsupportedAttachment(_TOO_COMPLEX)
        inflated, remaining = _inflate(view[stream.end() :], remaining)
        pages += len(_PAGE.findall(inflated))
    return pages


def _inflate(view: memoryview, budget: int) -> tuple[bytes, int]:
    """One Flate stream from the start of ``view``, and the work budget left.

    The input is read in chunks and every chunk's output is capped, so neither
    a bomb nor a stream that never ends costs more than ``budget``. Data that
    is not Flate inflates to nothing, as a stream with another filter must.
    """
    decompressor = zlib.decompressobj()
    parts: list[bytes] = []
    for offset in range(0, len(view), _INFLATE_CHUNK):
        chunk = view[offset : offset + _INFLATE_CHUNK]
        try:
            out = decompressor.decompress(chunk, budget + 1)
        except zlib.error:
            return b"", budget
        if decompressor.unconsumed_tail:
            raise UnsupportedAttachment(_TOO_COMPLEX)
        # Input after the stream's end is the rest of the file, not this stream's work.
        consumed = len(chunk) - len(decompressor.unused_data)
        budget -= consumed + len(out)
        if budget < 0:
            raise UnsupportedAttachment(_TOO_COMPLEX)
        parts.append(out)
        if decompressor.eof:
            break
    return b"".join(parts), budget
