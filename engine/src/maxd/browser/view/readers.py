"""The tab readers' results, as the model reads them: page text inside the fence.

``browser_console``, ``browser_network`` and ``browser_extract`` say what the
page wrote, asked and holds; all of it is a page's own words, so all of it
leaves inside ``fence_untrusted`` with a fresh nonce, as a look does. The
bodies are built here, apart from the driver, so they are unit-tested without
Chromium.
"""

from collections.abc import Callable, Iterable, Sequence

from maxd.browser.snapshot import fence_untrusted
from maxd.browser.watch.console import ConsoleEntry, console_lines
from maxd.browser.watch.extract import record_lines
from maxd.browser.watch.network import Fetched, call_lines
from maxd.json_types import JsonValue


def render_console(
    url: str,
    entries: Iterable[ConsoleEntry],
    level: str | None,
    limit: int,
    nonce: str,
    redact: Callable[[str], str],
) -> str:
    """The tab's console lines of ``level`` (all when none), newest first, fenced.

    ``redact`` runs on each line's text before it is cut (task 639)."""
    lines: list[str] = console_lines(entries, level, limit, redact)
    header: str = (
        f"# console: {len(lines)} line(s), newest first"
        if lines
        else "# no console messages or uncaught errors on this page yet"
    )
    return fence_untrusted(url, "\n".join([header, *lines]), nonce)


def render_calls(
    url: str,
    calls: Iterable[Fetched],
    needle: str,
    limit: int,
    nonce: str,
    redact: Callable[[str], str],
) -> str:
    """The tab's background calls, newest first, fenced; each line starts with its number.

    ``redact`` runs on each address before the needle is matched (task 639)."""
    lines: list[str] = call_lines(calls, needle, limit, redact)
    header: str = (
        f"# {len(lines)} background call(s), newest first; "
        "browser_network with a number reads one answer"
        if lines
        else "# no XHR or fetch calls on this page match"
    )
    return fence_untrusted(url, "\n".join([header, *lines]), nonce)


def render_answer(url: str, number: int, answer: str, nonce: str) -> str:
    """One call's answer, fenced."""
    header: str = f"# answer to call #{number}, {len(answer):,} characters"
    return fence_untrusted(url, f"{header}\n{answer}", nonce)


def render_records(url: str, found: Sequence[JsonValue], nonce: str) -> str:
    """The records a CSS spec read, one JSON line each, fenced."""
    lines: list[str] = record_lines(list(found))
    header: str = (
        f"# {len(lines)} record(s), one JSON object a line"
        if lines
        else "# no records: the selector matched nothing on this page"
    )
    return fence_untrusted(url, "\n".join([header, *lines]), nonce)
