"""The installer's log tail: bounded, and cleaned when the owner asks for it.

The installer writes uv's own output into ``engine-install.log``, so the file
carries the home folder, ``file://`` URLs and, on a failure, the URL of a
download with its query string. This module is the one place that removes
them. The member leaves only with ``--with-install-log``, because no pattern
can type a line of a tool's output: a member cleaned by rules is still free
text, and the owner should read it before sending it.
"""

import re
from pathlib import Path
from urllib.parse import quote

MAX_LINES = 50
"""How many lines of the log the tail carries."""
MAX_BYTES = 8 * 1024
"""How many bytes of that tail may be written."""
LOG_NAME = "engine-install.log"
"""The installer's log, in the engine's log folder."""

_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
_USER = re.compile(r"/Users/[^/\s]+")


def home_spellings() -> tuple[str, ...]:
    """The home folder as the log writes it: plain, percent-encoded, as a URL.

    The encoded spelling keeps every slash and escapes only what a path cannot
    carry (a space becomes ``%20``); that is what a ``file://`` URL holds, where
    ``quote(home, safe="")`` would write ``%2F…`` and match nothing.
    """
    home = Path.home()
    plain = str(home)
    return (plain, quote(plain, safe="/"), home.as_uri())


def cleaned(text: str, spellings: tuple[str, ...]) -> str:
    """``text`` with the home folder, every URL and every account name removed."""
    for spelling in spellings:
        text = text.replace(spelling, "~")
    text = _URL.sub("<url>", text)
    return _USER.sub("/Users/<user>", text)


def install_tail(log_dir: Path) -> bytes:
    """The last lines of the installer's log, cleaned, bounded and encoded."""
    path = log_dir / LOG_NAME
    if not path.is_file():
        return b""
    text = path.read_text("utf-8", errors="replace")
    tail = cleaned("\n".join(text.splitlines()[-MAX_LINES:]), home_spellings())
    return tail.encode()[:MAX_BYTES]
