"""Feed item pictures from cited source pages (task 909)."""

import asyncio
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar, cast

import pytest

from maxd.media.feed_picture import FeedPictures, cited_source_urls
from maxd.media.pictures import MAX_PAGE_BYTES, MAX_PICTURE_BYTES, CardPictures
from maxd.net.fetch import FetchLimits, WebFetcher
from maxd.store.media import MediaStore

_FIXTURES = Path(__file__).parent.parent / "fixtures" / "feed_picture"
_OG = b"\x89PNG\r\n\x1a\n" + b"\x01" * 64
_TWITTER = b"\x89PNG\r\n\x1a\n" + b"\x02" * 64
_TOUCH = b"\x89PNG\r\n\x1a\n" + b"\x03" * 64
_BIG = b"\x89PNG\r\n\x1a\n" + b"x" * MAX_PICTURE_BYTES
_IMAGES = {"/og.png": _OG, "/twitter.png": _TWITTER, "/touch.png": _TOUCH, "/big.png": _BIG}
_PAGES = frozenset({"og.html", "twitter.html", "icon.html", "plain.html", "big.html"})


class _Handler(BaseHTTPRequestHandler):
    hits: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        type(self).hits.append(self.path)
        name = self.path.lstrip("/")
        if name in _PAGES:
            status, kind, body = 200, "text/html; charset=utf-8", (_FIXTURES / name).read_bytes()
        elif self.path in _IMAGES:
            status, kind, body = 200, "image/png", _IMAGES[self.path]
        else:
            status, kind, body = 404, "text/plain", b"yok"
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return None


@pytest.fixture
def site() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        _, port = cast(tuple[str, int], server.server_address)
        _Handler.hits = []
        yield f"http://localhost:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


async def _allow(_url: str) -> bool:
    return True


def _bytes(tmp_path: Path, pages: list[str]) -> bytes | None:
    store = MediaStore(tmp_path / "maxd.sqlite3", tmp_path / "artifacts" / "media")
    hosts = frozenset({"localhost"})
    pictures = CardPictures(
        store,
        WebFetcher(hosts, FetchLimits(2.0, 2.0, MAX_PAGE_BYTES, 3)),
        WebFetcher(hosts, FetchLimits(2.0, 2.0, MAX_PICTURE_BYTES, 3)),
        2.0,
    )
    key = asyncio.run(FeedPictures(pictures).for_sources(pages, _allow))
    record = store.get(key) if key is not None else None
    return store.path(record).read_bytes() if record is not None else None


def test_cited_source_urls_keep_order_and_trim_markdown(site: str) -> None:
    text = f"[First]({site}/og.html). Again {site}/og.html, then ({site}/plain.html), end."
    assert cited_source_urls(text) == [f"{site}/og.html", f"{site}/plain.html"]


def test_picture_order_is_og_twitter_top_icon_then_none(site: str, tmp_path: Path) -> None:
    assert _bytes(tmp_path / "og", [f"{site}/og.html", f"{site}/twitter.html"]) == _OG
    assert _bytes(tmp_path / "tw", [f"{site}/twitter.html"]) == _TWITTER
    assert _bytes(tmp_path / "icon", [f"{site}/icon.html"]) == _TOUCH
    assert _bytes(tmp_path / "plain", [f"{site}/plain.html"]) is None


def test_cited_pages_are_read_before_the_top_icon(site: str, tmp_path: Path) -> None:
    assert _bytes(tmp_path / "a", [f"{site}/plain.html", f"{site}/og.html"]) == _OG
    assert _bytes(tmp_path / "b", [f"{site}/icon.html", f"{site}/twitter.html"]) == _TWITTER
    assert _bytes(tmp_path / "c", [f"{site}/plain.html", f"{site}/icon.html"]) is None


def test_an_oversized_picture_is_refused(site: str, tmp_path: Path) -> None:
    assert _bytes(tmp_path, [f"{site}/big.html"]) is None
    assert "/big.png" in _Handler.hits
