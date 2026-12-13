"""The PDF worker: reads one PDF from stdin with PDFKit and prints its text.

The engine never parses a PDF in its own process (see :mod:`maxd.web.pdf`).
This module runs in a separate interpreter: the bytes arrive on stdin, the
text leaves on stdout, and a refusal leaves a single token on stderr with
:data:`maxd.web.pdf.EXIT_REFUSED`. The parent kills this process when it runs
past its deadline, so a hang here costs one worker, not the engine.

Pages are read one at a time and reading stops early at the page limit and
the character limit, so a thousand-page or huge PDF cannot fill memory.

It can also be imported: the reading below takes a reader, so a test covers
the limits with a stand-in and needs no PDFKit.
"""

import sys
from importlib import import_module
from typing import Protocol, cast

from maxd.web.pdf import EXIT_REFUSED

#: The most pages read from one PDF.
MAX_PAGES = 250

#: The most characters one PDF may contribute.
MAX_TEXT_CHARS = 200_000

#: What separates one page's text from the next: PDFKit ends a page's text
#: without a line break, so joined bare, a page's last word runs into the
#: next page's first.
PAGE_BREAK = "\n\n"


class PdfRefused(Exception):
    """A PDF the worker refuses, named by one token for the parent to render."""

    def __init__(self, refusal: str) -> None:
        super().__init__(refusal)
        self.refusal: str = refusal


class Document(Protocol):
    """One open PDF, as far as the worker needs it."""

    def is_locked(self) -> bool: ...

    def page_count(self) -> int: ...

    def page_text(self, index: int) -> str: ...


class DocumentReader(Protocol):
    """A PDF binary reader; PDFKit is one."""

    def open(self, data: bytes) -> Document | None: ...


class _PdfPage(Protocol):
    def string(self) -> str | None: ...


class _PdfDocument(Protocol):
    def isLocked(self) -> bool: ...

    def pageCount(self) -> int: ...

    def pageAtIndex_(self, index: int) -> _PdfPage: ...


class _NsData(Protocol):
    def dataWithBytes_length_(self, data: bytes, length: int) -> object: ...


class _PdfDocumentClass(Protocol):
    def alloc(self) -> "_PdfDocumentClass": ...

    def initWithData_(self, data: object) -> _PdfDocument | None: ...


class _Foundation(Protocol):
    NSData: _NsData


class _Quartz(Protocol):
    PDFDocument: _PdfDocumentClass


class _PdfKitDocument:
    """One PDFKit document behind :class:`Document`."""

    def __init__(self, document: _PdfDocument) -> None:
        self._document = document

    def is_locked(self) -> bool:
        return self._document.isLocked()

    def page_count(self) -> int:
        return self._document.pageCount()

    def page_text(self, index: int) -> str:
        return self._document.pageAtIndex_(index).string() or ""


class PdfKitReader:
    """PDFKit, imported when a PDF is read rather than when the engine starts."""

    def open(self, data: bytes) -> Document | None:
        foundation = cast(_Foundation, import_module("Foundation"))
        quartz = cast(_Quartz, import_module("Quartz"))
        opened = quartz.PDFDocument.alloc().initWithData_(
            foundation.NSData.dataWithBytes_length_(data, len(data))
        )
        if opened is None:
            return None
        return _PdfKitDocument(opened)


def read_document(data: bytes, reader: DocumentReader) -> str:
    """The text of ``data``, pages apart by ``PAGE_BREAK``, up to the page and text limits."""
    document = reader.open(data)
    if document is None:
        raise PdfRefused("unreadable")
    if document.is_locked():
        raise PdfRefused("locked")
    parts: list[str] = []
    read = 0
    for index in range(min(document.page_count(), MAX_PAGES)):
        page = document.page_text(index)
        read += len(page) if not parts else len(PAGE_BREAK) + len(page)
        parts.append(page)
        if read >= MAX_TEXT_CHARS:
            break
    return PAGE_BREAK.join(parts)[:MAX_TEXT_CHARS]


def main() -> int:
    """Reads one PDF from stdin; the exit code says what happened."""
    data = sys.stdin.buffer.read()
    if sys.platform != "darwin":
        print("unavailable", file=sys.stderr)
        return EXIT_REFUSED
    try:
        text = read_document(data, PdfKitReader())
    except PdfRefused as refused:
        print(refused.refusal, file=sys.stderr)
        return EXIT_REFUSED
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
