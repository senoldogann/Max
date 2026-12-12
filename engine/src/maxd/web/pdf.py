"""PDF text through PDFKit, read in a worker process of its own.

PDFKit comes with the Quartz bindings the engine already depends on, so a
PDF needs no new dependency. A scanned PDF has no text layer, so its text
can be empty; off the Mac there is no PDFKit, and reading a PDF is refused
with a typed error rather than answered with an empty page.

PDFKit parses bytes from the web, and a broken or crafted file can hang or
crash the process that reads it. So the reading happens in a worker process
started with the engine's own interpreter, isolated from the working
directory and from this process's environment: the bytes go in on its stdin,
the text comes back on its stdout, and a worker that runs past the deadline,
or whose caller is cancelled, is killed and waited for. A refusal the worker
can name comes back as text; anything else is reported as a PDF that could
not be read, and the engine keeps running.
"""

import asyncio
import os
import sys
from collections.abc import Mapping, Sequence

#: The worker's exit code for a refusal it named on stderr.
EXIT_REFUSED = 3

#: How long a PDF may take before its worker is killed.
WORKER_TIMEOUT_SECONDS = 20

#: The only variables the worker inherits: what an interpreter needs to start.
#: Nothing else of this process reaches it, so no ``MAX_*`` value can.
_ENVIRONMENT_KEYS: tuple[str, ...] = ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")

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
    """The command that starts a PDF worker: this interpreter, isolated, on the worker module."""
    return (sys.executable, "-I", "-m", "maxd.web.pdf_worker")


def worker_environment(environment: Mapping[str, str]) -> dict[str, str]:
    """The worker's environment, built from an allow-list rather than filtered from this one."""
    return {key: environment[key] for key in _ENVIRONMENT_KEYS if key in environment}


async def pdf_to_text(data: bytes, url: str) -> str:
    """The text layer of the PDF ``data``, which was read from ``url``."""
    if sys.platform != "darwin":
        raise PdfUnavailable(_REFUSALS["unavailable"])
    return await read_pdf_in_worker(worker_command(), data, url, WORKER_TIMEOUT_SECONDS)


async def read_pdf_in_worker(
    command: Sequence[str], data: bytes, url: str, timeout_seconds: float
) -> str:
    """Runs ``command`` on ``data`` and returns the text it printed.

    The worker reads page by page and stops at its page and character limits.
    A worker that runs past ``timeout_seconds``, or whose caller is cancelled,
    is killed and waited for; this function only raises :class:`PdfUnavailable`,
    whatever the worker did.
    """
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=worker_environment(os.environ),
        )
    except OSError as error:
        raise PdfUnavailable(
            f"The PDF at {url} could not be read: its reader did not start."
        ) from error
    try:
        async with asyncio.timeout(timeout_seconds):
            stdout, stderr = await process.communicate(data)
    except TimeoutError as expired:
        raise PdfUnavailable(
            f"The PDF at {url} took too long to read, so it was not read."
        ) from expired
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode == EXIT_REFUSED:
        refusal = stderr.decode("utf-8", "replace").strip()
        template = _REFUSALS.get(refusal)
        if template is None:
            raise PdfUnavailable(f"The PDF at {url} could not be read.")
        raise PdfUnavailable(template.format(url=url))
    if process.returncode != 0:
        raise PdfUnavailable(f"The PDF at {url} could not be read.")
    return stdout.decode("utf-8", "replace")
