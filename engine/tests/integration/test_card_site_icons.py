"""A card with no picture of its own gets the site's icon (task 882).

Found by the owner: cards in chat drew the site's initial letter. A real
local site serves the pages, as in ``test_card_pictures.py``.
"""

import asyncio
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar, cast

import pytest

from maxd.media.pictures import MAX_PAGE_BYTES, MAX_PICTURE_BYTES, CardPictures
from maxd.net.fetch import FetchLimits, WebFetcher
from maxd.store.media import MediaStore

_PRODUCT = b"\x89PNG\r\n\x1a\n" + b"\x01" * 64
_TOUCH = b"\x89PNG\r\n\x1a\n" + b"\x02" * 64
_ROOT = b"\x89PNG\r\n\x1a\n" + b"\x03" * 64


class _Handler(BaseHTTPRequestHandler):
    """One site; ``root_icon`` says whether it serves ``/apple-touch-icon.png``."""

    hits: ClassVar[list[str]] = []
    root_icon: ClassVar[bool] = True

    def do_GET(self) -> None:
        type(self).hits.append(self.path)
        pages = {
            "/product": '<meta property="og:image" content="/product.png">'
            '<link rel="apple-touch-icon" href="/touch.png">',
            "/broken-product": '<meta property="og:image" content="/missing.png">'
            '<link rel="apple-touch-icon" href="/touch.png">',
            "/linked-icon": '<link rel="apple-touch-icon" href="/touch.png">',
            "/plain": "<title>Only words</title>",
        }
        images = {"/product.png": _PRODUCT, "/touch.png": _TOUCH}
        if self.path in pages:
            body = f"<!doctype html><html><head>{pages[self.path]}</head><body></body></html>"
            self._reply(200, "text/html; charset=utf-8", body.encode())
        elif self.path in images:
            self._reply(200, "image/png", images[self.path])
        elif self.path == "/apple-touch-icon.png" and type(self).root_icon:
            self._reply(200, "image/png", _ROOT)
        else:
            self._reply(404, "text/plain", b"yok")

    def _reply(self, status: int, media_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", media_type)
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
        _Handler.root_icon = True
        yield f"http://localhost:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


async def _allow(_url: str) -> bool:
    return True


def _bytes(tmp_path: Path, cards: list[tuple[str, str | None]]) -> list[bytes | None]:
    """Each card's stored picture bytes, or ``None`` when it has none."""
    store = MediaStore(tmp_path / "maxd.sqlite3", tmp_path / "artifacts" / "media")
    hosts = frozenset({"localhost"})
    pictures = CardPictures(
        store,
        WebFetcher(hosts, FetchLimits(2.0, 2.0, MAX_PAGE_BYTES, 3)),
        WebFetcher(hosts, FetchLimits(2.0, 2.0, MAX_PICTURE_BYTES, 3)),
        2.0,
    )
    images = asyncio.run(pictures.for_cards(cards, _allow))
    found: list[bytes | None] = []
    for image in images:
        record = store.get(image.id) if image is not None else None
        found.append(store.path(record).read_bytes() if record is not None else None)
    return found


def test_the_product_picture_beats_the_site_icon(site: str, tmp_path: Path) -> None:
    assert _bytes(tmp_path, [(f"{site}/product", None)]) == [_PRODUCT]


def test_a_broken_product_picture_falls_back_to_the_linked_icon(site: str, tmp_path: Path) -> None:
    assert _bytes(tmp_path, [(f"{site}/broken-product", None)]) == [_TOUCH]


def test_a_page_with_only_an_icon_link_gets_that_icon(site: str, tmp_path: Path) -> None:
    assert _bytes(tmp_path, [(f"{site}/linked-icon", None)]) == [_TOUCH]


def test_a_page_naming_nothing_gets_the_root_touch_icon(site: str, tmp_path: Path) -> None:
    assert _bytes(tmp_path, [(f"{site}/plain", None)]) == [_ROOT]


def test_a_page_that_cannot_be_read_still_gets_the_root_icon(site: str, tmp_path: Path) -> None:
    assert _bytes(tmp_path, [(f"{site}/gone", None)]) == [_ROOT]


def test_a_broken_model_picture_falls_back_to_the_root_icon_without_reading_the_page(
    site: str, tmp_path: Path
) -> None:
    """Task 626 review still holds: with an image_url the page is never read."""
    assert _bytes(tmp_path, [(f"{site}/product", f"{site}/missing.png")]) == [_ROOT]
    assert "/product" not in _Handler.hits


def test_a_site_with_no_picture_and_no_icon_leaves_the_card_without_one(
    site: str, tmp_path: Path
) -> None:
    _Handler.root_icon = False
    assert _bytes(tmp_path, [(f"{site}/plain", None), (f"{site}/product", None)]) == [
        None,
        _PRODUCT,
    ]
