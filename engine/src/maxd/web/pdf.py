"""PDF text through PDFKit, the PDF reader of macOS.

PDFKit comes with the Quartz bindings the engine already depends on, so a
PDF needs no new dependency. A scanned PDF has no text layer, so its text
can be empty; off the Mac there is no PDFKit, and reading a PDF is refused
with a typed error rather than answered with an empty page.

The framework is imported when a PDF is read, not when the engine starts,
so the tool loads where PDFKit is not installed.
"""

import sys
from importlib import import_module
from typing import Protocol, cast


class PdfUnavailable(Exception):
    """A PDF that cannot be read here, or at all; the text is the owner's answer."""


class _PdfDocument(Protocol):
    def isLocked(self) -> bool: ...

    def pageCount(self) -> int: ...

    def string(self) -> str | None: ...


class _NsData(Protocol):
    def dataWithBytes_length_(self, data: bytes, length: int) -> object: ...


class _PdfDocumentClass(Protocol):
    def alloc(self) -> "_PdfDocumentClass": ...

    def initWithData_(self, data: object) -> _PdfDocument | None: ...


class _Foundation(Protocol):
    NSData: _NsData


class _Quartz(Protocol):
    PDFDocument: _PdfDocumentClass


def pdf_to_text(data: bytes, url: str) -> str:
    """The text layer of the PDF ``data``, which was read from ``url``."""
    if sys.platform != "darwin":
        raise PdfUnavailable(
            "PDF reading uses the Mac's own PDFKit, and this engine is not running on a Mac."
        )
    foundation = cast(_Foundation, import_module("Foundation"))
    quartz = cast(_Quartz, import_module("Quartz"))
    opened: _PdfDocument | None = quartz.PDFDocument.alloc().initWithData_(
        foundation.NSData.dataWithBytes_length_(data, len(data))
    )
    if opened is None:
        raise PdfUnavailable(f"The PDF at {url} could not be opened.")
    if opened.isLocked():
        raise PdfUnavailable(f"The PDF at {url} is password protected, so it was not read.")
    return opened.string() or ""
