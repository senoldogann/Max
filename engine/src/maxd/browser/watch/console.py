"""What a tab's page wrote to its console, and the errors it did not catch.

Ported from Dot's ``src/dotagent/browser/console.py`` at commit ``c72dfdb3e``
(``ConsoleEntry``, ``note_message``, ``note_page_error``, ``console_lines``):
the same levels, the same cut, and the same "newest first, ``limit`` at most"
listing. A page's own text is hidden of the values that name a secret
(``maxd.browser.watch.secrets``), which Dot did outside its yolo mode.

Read only: nothing runs in the page, and only a bounded few messages are kept.
"""

from collections import deque
from collections.abc import Iterable

from playwright.async_api import ConsoleMessage
from playwright.async_api import Error as PlaywrightError

from maxd.browser.watch.secrets import hidden_text

#: The messages a tab keeps, newest last: a page that logs in a loop cannot grow it.
KEPT_MESSAGES: int = 100
#: The levels a message is listed under; a type that is none of these is a log line.
LEVELS: tuple[str, ...] = ("error", "warning", "info", "log", "debug")
#: How much of one message is kept, and how much of it is shown.
_KEPT_CHARS: int = 2000
SHOWN_CHARS: int = 400


class ConsoleEntry:
    """One console message or uncaught error: its level, text and script line."""

    __slots__ = ("level", "line", "text", "uncaught", "url")

    def __init__(self, level: str, text: str, url: str, line: int, uncaught: bool) -> None:
        self.level = level
        self.text = text
        self.url = url
        self.line = line
        self.uncaught = uncaught

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ConsoleEntry):
            return NotImplemented
        return (
            self.level == other.level
            and self.text == other.text
            and self.url == other.url
            and self.line == other.line
            and self.uncaught == other.uncaught
        )

    def __repr__(self) -> str:
        return (
            f"ConsoleEntry(level={self.level!r}, text={self.text!r}, "
            f"url={self.url!r}, line={self.line}, uncaught={self.uncaught})"
        )


def cut(text: str, limit: int) -> str:
    """``text`` on one line, cut to ``limit`` characters with an ellipsis."""
    flat: str = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 1]}…"


def note_message(kept: deque[ConsoleEntry], message: ConsoleMessage) -> None:
    """Keep ``message``, a line of the page's console, among a tab's.

    A Playwright type that is no level (``dir``, ``table``, ``trace``) is a log.
    """
    where = message.location
    kept.append(
        ConsoleEntry(
            level=message.type if message.type in LEVELS else "log",
            text=cut(message.text, _KEPT_CHARS),
            url=str(where.get("url") or ""),
            line=int(where.get("lineNumber") or 0),
            uncaught=False,
        )
    )


def note_page_error(kept: deque[ConsoleEntry], error: PlaywrightError) -> None:
    """Keep ``error``, an exception no script of the page caught, as an error."""
    words: str = f"{error.name}: {error.message}" if error.name else error.message
    kept.append(
        ConsoleEntry(level="error", text=cut(words, _KEPT_CHARS), url="", line=0, uncaught=True)
    )


def console_lines(entries: Iterable[ConsoleEntry], level: str | None, limit: int) -> list[str]:
    """The entries of ``level`` (all when none), newest first, ``limit`` at most.

    Each is one line: its level, an uncaught error marked, its text cut short
    with the values that name a secret hidden, and the script line that wrote it.
    """
    shown: list[str] = []
    ordered: list[ConsoleEntry] = list(entries)
    for entry in reversed(ordered):
        if level is not None and entry.level != level:
            continue
        mark: str = "uncaught " if entry.uncaught else ""
        where: str = f" ({hidden_text(entry.url)}:{entry.line})" if entry.url else ""
        shown.append(f"{entry.level} {mark}{cut(hidden_text(entry.text), SHOWN_CHARS)}{where}")
        if len(shown) >= limit:
            break
    return shown
