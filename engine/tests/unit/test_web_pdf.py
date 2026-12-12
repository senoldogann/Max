"""The PDF worker: its page and text limits, its refusals, and its parent.

The tests need no PDFKit: the worker's reading takes a reader, so a stand-in
covers the limits. The parent side runs real worker commands, so a worker
that hangs, crashes or refuses is covered against the interpreter itself.
"""

import sys

import pytest

from maxd.web import pdf_worker
from maxd.web.pdf import (
    EXIT_REFUSED,
    PdfUnavailable,
    pdf_to_text,
    read_pdf_in_worker,
    worker_command,
)
from maxd.web.pdf_worker import MAX_PAGES, MAX_TEXT_CHARS, PdfRefused, read_document

_URL = "https://example.com/a.pdf"


def _python(code: str) -> tuple[str, ...]:
    """A worker command that runs ``code`` in this interpreter."""
    return (sys.executable, "-c", code)


def _refusal(command_code: str, token: str) -> tuple[str, ...]:
    """A worker command that names ``token`` on stderr and refuses."""
    return _python(f"{command_code}; print({token!r}, file=sys.stderr); sys.exit({EXIT_REFUSED})")


class _Document:
    """A stand-in PDF: ``pages`` pages of ``page`` text each."""

    def __init__(self, pages: int, page: str, locked: bool) -> None:
        self._pages = pages
        self._page = page
        self._locked = locked
        self.read: int = 0

    def is_locked(self) -> bool:
        return self._locked

    def page_count(self) -> int:
        return self._pages

    def page_text(self, index: int) -> str:
        assert index < self._pages
        self.read += 1
        return self._page


class _Reader:
    def __init__(self, document: _Document | None) -> None:
        self._document = document

    def open(self, data: bytes) -> _Document | None:
        assert data.startswith(b"%PDF")
        return self._document


def test_reading_stops_at_the_page_limit() -> None:
    document = _Document(MAX_PAGES + 50, "p", locked=False)
    text = read_document(b"%PDF-1.7\n", _Reader(document))
    assert text == "p" * MAX_PAGES
    assert document.read == MAX_PAGES


def test_reading_stops_at_the_text_limit() -> None:
    page = "x" * 10_000
    document = _Document(MAX_PAGES, page, locked=False)
    text = read_document(b"%PDF-1.7\n", _Reader(document))
    assert len(text) == MAX_TEXT_CHARS
    assert document.read == MAX_TEXT_CHARS // 10_000


def test_a_locked_pdf_is_refused() -> None:
    with pytest.raises(PdfRefused) as refused:
        read_document(b"%PDF-1.7\n", _Reader(_Document(1, "p", locked=True)))
    assert refused.value.refusal == "locked"


def test_an_unreadable_pdf_is_refused() -> None:
    with pytest.raises(PdfRefused) as refused:
        read_document(b"%PDF-1.7\n", _Reader(None))
    assert refused.value.refusal == "unreadable"


def test_the_worker_returns_the_text_it_read() -> None:
    command = _python("import sys\nsys.stdout.write(sys.stdin.buffer.read().decode().upper())")
    assert read_pdf_in_worker(command, b"%PDF-1.7\nhello", _URL, 10) == "%PDF-1.7\nHELLO"


def test_a_hanging_worker_is_killed_and_reported() -> None:
    command = _python("import time\ntime.sleep(30)")
    with pytest.raises(PdfUnavailable) as refused:
        read_pdf_in_worker(command, b"%PDF-1.7\n", _URL, 0.5)
    assert "took too long" in str(refused.value)


def test_a_crashing_worker_is_reported() -> None:
    command = _python("raise SystemExit(7)")
    with pytest.raises(PdfUnavailable) as refused:
        read_pdf_in_worker(command, b"%PDF-1.7\n", _URL, 10)
    assert str(refused.value) == f"The PDF at {_URL} could not be read."


def test_a_worker_that_does_not_start_is_reported() -> None:
    with pytest.raises(PdfUnavailable) as refused:
        read_pdf_in_worker(("/nonexistent/pdf-worker",), b"%PDF-1.7\n", _URL, 10)
    assert "did not start" in str(refused.value)


def test_a_worker_refusal_names_the_problem() -> None:
    command = _refusal("import sys", "locked")
    with pytest.raises(PdfUnavailable) as refused:
        read_pdf_in_worker(command, b"%PDF-1.7\n", _URL, 10)
    assert str(refused.value) == f"The PDF at {_URL} is password protected, so it was not read."


def test_an_unknown_worker_refusal_stays_generic() -> None:
    command = _refusal("import sys", "nonsense")
    with pytest.raises(PdfUnavailable) as refused:
        read_pdf_in_worker(command, b"%PDF-1.7\n", _URL, 10)
    assert str(refused.value) == f"The PDF at {_URL} could not be read."


@pytest.mark.skipif(sys.platform == "darwin", reason="on the Mac the worker would read the PDF")
def test_the_real_worker_refuses_off_the_mac() -> None:
    with pytest.raises(PdfUnavailable) as refused:
        read_pdf_in_worker(worker_command(), b"%PDF-1.7\n", _URL, 20)
    assert str(refused.value) == (
        "PDF reading uses the Mac's own PDFKit, and this engine is not running on a Mac."
    )


@pytest.mark.skipif(sys.platform == "darwin", reason="on the Mac PDFKit is installed")
def test_a_pdf_is_refused_off_the_mac() -> None:
    with pytest.raises(PdfUnavailable) as refused:
        pdf_to_text(b"%PDF-1.7\n", _URL)
    assert str(refused.value) == (
        "PDF reading uses the Mac's own PDFKit, and this engine is not running on a Mac."
    )


def test_the_worker_module_is_importable_without_pdfkit() -> None:
    assert pdf_worker.MAX_PAGES > 0
    assert pdf_worker.MAX_TEXT_CHARS > 0
