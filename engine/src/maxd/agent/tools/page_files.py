"""A page in the Max workspace, shown whole (task 559, ported from Dot's
``tools/page_files.py`` at ``c72dfdb3e``, see ``docs/browser-parity.md``).

``present_page`` builds on ``present_items``: instead of cards, the reply
carries one page item holding the page's HTML with the files it names
written in — its style sheets and scripts inline, its pictures, sounds,
videos and fonts as ``data:`` addresses — since a shown page is sandboxed
and loads nothing from this Mac. The sandbox is a content-security policy
written into the page: nothing loads from the network or the disk, frames
and objects load nothing at all.

A file is written in only when it stands inside the workspace once its
links are followed; a page or a named file outside the workspace is
refused or left out and named, never read. The whole page must fit the
stored reply, so an oversized page is refused with its size, not dropped
silently later.
"""

import base64
import mimetypes
import re
from dataclasses import dataclass, field
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from secrets import token_hex
from typing import cast
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.rich_items import MAX_TITLE, items_bytes, items_overflow, page_item

#: The largest shown page, HTML and written-in files together, in UTF-8
#: bytes, before it is read whole. The stored reply's items budget
#: (``rich_items.ITEMS_MAX_BYTES``) is checked on the page as stored too.
PAGE_MAX_BYTES = 56_000

#: The sandbox a shown page runs in: no network, no disk, no frames; only
#: what is written into the page itself (inline style and script, data:
#: pictures, media and fonts) may load.
PAGE_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data:; media-src data:; font-src data:; base-uri 'none'; form-action 'none'"
)

#: Attributes naming a file a tag shows or plays, written in as data:.
_SHOWN: dict[str, tuple[str, ...]] = {
    "img": ("src",),
    "source": ("src",),
    "audio": ("src",),
    "video": ("src", "poster"),
    "track": ("src",),
    "input": ("src",),
    "image": ("href", "xlink:href"),
}
#: What a frame, an object and an embed name: the sandbox lets none of them
#: load anything, so they are named as not loaded, never written in.
_FRAMED: dict[str, str] = {"iframe": "src", "embed": "src", "object": "data"}
_CSS_URL: re.Pattern[str] = re.compile(
    r"""url\(\s{0,64}(?P<quote>['"]?)(?P<url>[^'"()\s]{1,2048})(?P=quote)\s{0,64}\)"""
)
_HEAD: re.Pattern[str] = re.compile(r"<head[^>]*>", re.IGNORECASE)
_TITLE: re.Pattern[str] = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


class PageRefused(Exception):
    """Why a page cannot be shown; the message is the tool result."""


@dataclass
class PageFiles:
    """A page with its named files written in, and what was left out."""

    html: str
    title: str
    written: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)
    framed: list[str] = field(default_factory=list)


def _inside(workspace: Path, candidate: Path) -> Path | None:
    """``candidate`` resolved, when it stands inside ``workspace``; else ``None``.

    Links are followed before the check, so a link out of the workspace
    names a file outside it and is refused like any other outside path.
    """
    resolved = candidate.resolve()
    return resolved if resolved.is_relative_to(workspace) else None


def _beside(url: str) -> str | None:
    """The relative path ``url`` names beside the page, or ``None``.

    ``None`` for a web address, a ``data:`` one, a fragment alone, or a
    path from the root: none of those is a file beside the page.
    """
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
        return None
    return unquote(parts.path)


class _Tags(HTMLParser):
    """The start tags of a page, each with where it stands in the text."""

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=False)
        self._lines = [0, *(match.end() for match in re.finditer("\n", text))]
        self.tags: list[tuple[int, int, str, list[tuple[str, str | None]], bool]] = []

    def _here(self) -> int:
        line, column = self.getpos()
        return self._lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        start = self._here()
        written = self.get_starttag_text() or ""
        self.tags.append((start, start + len(written), tag, attrs, written.endswith("/>")))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def _start_tag(tag: str, attrs: list[tuple[str, str | None]], closed: bool) -> str:
    written = "".join(
        f" {name}" if value is None else f' {name}="{escape(value, quote=True)}"'
        for name, value in attrs
    )
    return f"<{tag}{written}{' /' if closed else ''}>"


class _Writer:
    """Writes the files a page names into it; each file is read once."""

    def __init__(self, workspace: Path, page_dir: Path, found: PageFiles) -> None:
        self._workspace = workspace
        self._page_dir = page_dir
        self._found = found
        self._cache: dict[Path, bytes | None] = {}

    def _read(self, url: str) -> bytes | None:
        """The bytes of the workspace file ``url`` names, or ``None``.

        A name outside the workspace, a missing file and a folder are all
        left out and named once; nothing outside is ever read.
        """
        relative = _beside(url)
        if relative is None:
            return None
        target = _inside(self._workspace, self._page_dir / relative)
        if target is None or not target.is_file():
            if url not in self._found.left_out:
                self._found.left_out.append(url)
            return None
        if target not in self._cache:
            self._cache[target] = target.read_bytes()
            self._found.written.append(url)
        return self._cache[target]

    def _data_url(self, url: str) -> str | None:
        data = self._read(url)
        if data is None:
            return None
        kind = mimetypes.guess_type(url)[0] or "application/octet-stream"
        return f"data:{kind};base64,{base64.b64encode(data).decode('ascii')}"

    def _css(self, text: str, base: Path) -> str:
        """A style sheet with the files its ``url(...)`` names written in."""

        def replace(match: re.Match[str]) -> str:
            url = match.group("url")
            relative = _beside(url)
            if relative is None:
                return match.group(0)
            saved = self._page_dir
            self._page_dir = base
            try:
                data_url = self._data_url(url)
            finally:
                self._page_dir = saved
            return match.group(0) if data_url is None else f'url("{data_url}")'

        return _CSS_URL.sub(replace, text)

    def tag(self, tag: str, attrs: list[tuple[str, str | None]], closed: bool) -> str | None:
        """The tag written again with its files in, or ``None`` to keep it as is."""
        values = dict(attrs)
        if tag in _FRAMED:
            named = values.get(_FRAMED[tag])
            if named and _beside(named) is not None and named not in self._found.framed:
                self._found.framed.append(named)
            return None
        if tag == "link" and "stylesheet" in (values.get("rel") or "").lower().split():
            href = values.get("href")
            data = self._read(href) if href else None
            if data is None or href is None:
                kept = [(name, value) for name, value in attrs if name != "href"]
                return _start_tag(tag, kept, closed)
            relative = _beside(href)
            base = (self._page_dir / relative).parent if relative else self._page_dir
            css = self._css(data.decode("utf-8", errors="replace"), base)
            return f"<style>{css}</style>"
        if tag == "script" and values.get("src"):
            src = values["src"] or ""
            data = self._read(src)
            if data is None:
                kept = [(name, value) for name, value in attrs if name != "src"]
                return _start_tag(tag, kept, False)
            kept = [(name, value) for name, value in attrs if name != "src"]
            script = data.decode("utf-8", errors="replace").replace("</script", "<\\/script")
            return f"{_start_tag(tag, kept, False)}{script}"
        changed = False
        rewritten: list[tuple[str, str | None]] = []
        for name, value in attrs:
            if value and name in _SHOWN.get(tag, ()):
                data_url = self._data_url(value)
                if data_url is not None:
                    value, changed = data_url, True
                elif _beside(value) is not None:
                    # Left out: the name goes too, so the shown page does
                    # not even point at a file outside the workspace.
                    changed = True
                    continue
            rewritten.append((name, value))
        return _start_tag(tag, rewritten, closed) if changed else None


def build_page(workspace: Path, path: str) -> PageFiles:
    """The workspace page at ``path`` (relative, or absolute inside), whole.

    Raises :class:`PageRefused` when the page stands outside the workspace,
    is missing, or the page with its files written in passes
    :data:`PAGE_MAX_BYTES`.
    """
    root = workspace.resolve()
    asked = Path(path)
    page = _inside(root, asked if asked.is_absolute() else root / asked)
    if page is None:
        raise PageRefused("A shown page must stand in the Max workspace; that path is outside it.")
    if not page.is_file():
        raise PageRefused(f"There is no page at {path} in the Max workspace.")
    html = page.read_text(encoding="utf-8", errors="replace")
    title_match = _TITLE.search(html)
    title = re.sub(r"\s+", " ", title_match.group(1)).strip() if title_match else page.name
    found = PageFiles(html=html, title=title[:MAX_TITLE] or page.name)
    writer = _Writer(root, page.parent, found)
    tags = _Tags(html)
    tags.feed(html)
    pieces: list[str] = []
    at = 0
    for start, end, tag, attrs, closed in tags.tags:
        replacement = writer.tag(tag, attrs, closed)
        if replacement is None:
            continue
        pieces.append(html[at:start])
        pieces.append(replacement)
        at = end
    pieces.append(html[at:])
    shown = "".join(pieces)
    csp = f'<meta http-equiv="Content-Security-Policy" content="{PAGE_CSP}">'
    head = _HEAD.search(shown)
    shown = shown[: head.end()] + csp + shown[head.end() :] if head else csp + shown
    found.html = shown
    size = len(shown.encode("utf-8"))
    if size > PAGE_MAX_BYTES:
        raise PageRefused(
            f"That page with its files written in is {size} bytes; a shown page "
            f"holds at most {PAGE_MAX_BYTES}. Make the page or its files smaller."
        )
    return found


class _PresentPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=4096)
    title: str = Field(default="", max_length=MAX_TITLE)


class PresentPage:
    """The typed tool that shows one workspace page whole in the reply."""

    def __init__(self, workspace: Path) -> None:
        self._workspace = workspace

    def registry(self) -> ToolRegistry:
        spec = ToolSpec(
            "present_page",
            "Show a page from the Max workspace whole inside the reply: give its "
            "path relative to the workspace. The files it names beside it (style "
            "sheets, scripts, pictures) are written into it, and it is shown "
            "sandboxed, loading nothing from the network or this Mac. A page "
            "outside the workspace is refused.",
            cast(JsonObject, _PresentPage.model_json_schema()),
        )
        return ToolRegistry(((spec, self.call),))

    async def call(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            payload = _PresentPage.model_validate(arguments)
        except ValidationError:
            return ToolResult("present_page takes the page's path in the workspace.", True)
        try:
            page = build_page(self._workspace, payload.path)
        except PageRefused as refused:
            return ToolResult(str(refused), True)
        title = payload.title or page.title
        item = page_item(f"call_{token_hex(8)}", title, page.html)
        over = items_overflow(run.activity.items(), item)
        if over > 0:
            # The stored reply would drop it, so it is never acknowledged
            # (task 762); the path is what the model can still give.
            return ToolResult(
                f"Not shown: {payload.path} takes {items_bytes([item])} bytes in the stored "
                f"reply, {over} more than this reply can still hold. Make the page or its "
                f"files smaller, or give the owner its workspace path {payload.path} instead.",
                True,
            )
        run.activity.add(item)
        notes = [f'Page "{title}" presented.']
        if page.written:
            notes.append(f"Written in: {', '.join(page.written)}.")
        if page.left_out:
            notes.append(
                f"Left out (outside the workspace or missing): {', '.join(page.left_out)}."
            )
        if page.framed:
            notes.append(f"Not loaded (frames and objects load nothing): {', '.join(page.framed)}.")
        return ToolResult(" ".join(notes), False)
