"""PDF text through PDFKit, read in a worker process of its own.

PDFKit comes with the Quartz bindings the engine already depends on, so a
PDF needs no new dependency. A scanned PDF has no text layer, so its text
can be empty; off the Mac there is no PDFKit, and reading a PDF is refused
with a typed error rather than answered with an empty page.

PDFKit parses bytes from the web, and a broken or crafted file can hang or
crash the process that reads it. So the reading happens in a worker process
started with the engine's own interpreter: the bytes go in on its stdin, the
text comes back on its stdout, and a worker that runs past the deadline is
killed. A refusal the worker can name comes back as text; anything else is
reported as a PDF that could not be read, and the engine keeps running.
"""

import subprocess
import sys
from collections.abc import Sequence

#: The worker's exit code for a refusal it named on stderr.
EXIT_REFUSED = 3

#: How long a PDF may take before its worker is killed.
WORKER_TIMEOUT_SECONDS = 20

#: The worker's answer for a PDF it could not read here, and the sentences the
#: owner reads for each one. A refusal never carries page text.
_REFUSALS: dict[str, str] = {
    "unavailable": (
        "PDF reading uses the Mac's own PDFKit, and this engine is not running on a Mac."
    ),
    "unreadable": "The PDF at {url} could not be opened.",
    "locked": "The PDF at {url} is password protected, so it was not read.",
}


class PdfUnavailable(Exception):
    """A PDF that cannot be read here, or at all; the text is the owner's answer."""


def worker_command() -> Sequence[str]:
    """The command that starts a PDF worker: this engine's own interpreter."""
    return (sys.executable, "-m", "maxd.web.pdf_worker")


def pdf_to_text(data: bytes, url: str) -> str:
    """The text layer of the PDF ``data``, which was read from ``url``."""
    if sys.platform != "darwin":
        raise PdfUnavailable(_REFUSALS["unavailable"])
    return read_pdf_in_worker(worker_command(), data, url, WORKER_TIMEOUT_SECONDS)


def read_pdf_in_worker(
    command: Sequence[str], data: bytes, url: str, timeout_seconds: float
) -> str:
    """Runs ``command`` on ``data`` and returns the text it printed.

    The worker reads page by page and stops at its page and character limits.
    A worker that runs past ``timeout_seconds`` is killed; this function only
    raises :class:`PdfUnavailable`, whatever the worker did.
    """
    try:
        done = subprocess.run(
            command,
            input=data,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as expired:
        raise PdfUnavailable(
            f"The PDF at {url} took too long to read, so it was not read."
        ) from expired
    except OSError as error:
        raise PdfUnavailable(
            f"The PDF at {url} could not be read: its reader did not start."
        ) from error
    if done.returncode == EXIT_REFUSED:
        refusal = done.stderr.decode("utf-8", "replace").strip()
        template = _REFUSALS.get(refusal)
        if template is None:
            raise PdfUnavailable(f"The PDF at {url} could not be read.")
        raise PdfUnavailable(template.format(url=url))
    if done.returncode != 0:
        raise PdfUnavailable(f"The PDF at {url} could not be read.")
    return done.stdout.decode("utf-8", "replace")
