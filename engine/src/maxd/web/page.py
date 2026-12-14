"""A page as readable text: the result type and the main-region choice."""

from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

_UNUSABLE_LINKS: tuple[str, ...] = (
    "#",
    "javascript:",
    "data:",
    "tel:",
    "sms:",
    "about:",
    "vbscript:",
)
_LINK_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_MAX_LINK_CHARS = 500
_MIN_MAIN_CHARS = 500
_MIN_MAIN_SHARE = 0.2


@dataclass(frozen=True, slots=True)
class ReadablePage:
    """A page as text: its title, its description, all its readable text and its main region."""

    title: str
    description: str
    text: str
    main: str


@dataclass
class Blocks:
    """Lines of text, each with whether the next line sits right under it (a list item, a row)."""

    lines: list[tuple[str, bool]] = field(default_factory=list)

    def add(self, text: str, tight: bool) -> None:
        cleaned = text.strip()
        if cleaned:
            self.lines.append((cleaned, tight))

    def joined(self) -> str:
        parts: list[str] = []
        previous_tight = False
        for index, (text, tight) in enumerate(self.lines):
            if index:
                parts.append("\n" if tight or previous_tight else "\n\n")
            parts.append(text)
            previous_tight = tight
        return "".join(parts).strip()


def usable_link(base: str, target: str) -> str | None:
    """The absolute address of a link, or ``None`` for an anchor, a script or a bad target."""
    cleaned = target.strip()
    if not cleaned or cleaned.lower().startswith(_UNUSABLE_LINKS):
        return None
    try:
        absolute = urljoin(base, cleaned)
        scheme = urlsplit(absolute).scheme
    except ValueError:
        return None
    return absolute if scheme in _LINK_SCHEMES and len(absolute) <= _MAX_LINK_CHARS else None


def main_region(page: ReadablePage) -> str:
    """The page's main text when it is a real region of the page, else all of its text.

    A main region is used only when it is at least 500 characters long and a
    fifth of the page: a page that wraps a single sentence in ``<article>``
    is read whole, or its navigation would become the read.
    """
    if len(page.main) < _MIN_MAIN_CHARS:
        return page.text
    if len(page.main) < len(page.text) * _MIN_MAIN_SHARE:
        return page.text
    return page.main
