"""Card pictures against a real local HTTP site (task 626).

Found on the owner's Mac: four shoe cards were stored with ``image: null``,
because the model's aria snapshots carry no image addresses while the pages
themselves named one. These tests serve pages on 127.0.0.1 and let the
fixture name ``localhost`` in the fetcher's test-only allowlist, as the
``web_fetch`` tests do; 127.0.0.1 itself stays refused, which is what the
private-host case checks.
"""

import asyncio
import threading
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar, cast

import pytest

from maxd.media.pictures import (
    MAX_PAGE_BYTES,
    MAX_PICTURE_BYTES,
    CardPictures,
)
from maxd.net.fetch import FetchAuthorizer, FetchLimits, WebFetcher
from maxd.rich_items import CardImage
from maxd.store.media import MediaStore

_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
_MODEL_PNG = b"\x89PNG\r\n\x1a\n" + b"\x01" * 64
_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
#: The slow page's real delay; the resolver's own budget is far below it.
_SLOW_SECONDS = 10.0


class _Handler(BaseHTTPRequestHandler):
    """One site: a page per picture shape, the pictures, and a slow page."""

    port: int = 0
    hits: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        type(self).hits.append(self.path)
        if self.path == "/og":
            self._html('<meta property="og:image" content="/picture.png">')
        elif self.path == "/jsonld":
            self._html(
                '<script type="application/ld+json">'
                '{"@type":"Product","image":{"@type":"ImageObject","url":"/picture.png"}}'
                "</script>"
            )
        elif self.path == "/private-local":
            self._html(
                f'<meta property="og:image" content="http://127.0.0.1:{self.port}/picture.png">'
            )
        elif self.path == "/private-metadata":
            self._html(
                '<meta property="og:image" content="http://169.254.169.254/latest/meta.png">'
            )
        elif self.path == "/slow":
            time.sleep(_SLOW_SECONDS)
            self._html('<meta property="og:image" content="/picture.png">')
        elif self.path == "/big":
            # The picture is named early; the page itself is far over
            # the read cap, as real product pages are.
            self._html(
                '<meta property="og:image" content="/picture.png"><!--' + "x" * (600 * 1024) + "-->"
            )
        elif self.path == "/fallback":
            self._html(
                '<meta property="og:image" content="/missing.png">'
                '<meta name="twitter:image" content="/picture.png">'
            )
        elif self.path == "/body-jsonld":
            self._reply(
                200,
                "text/html; charset=utf-8",
                (
                    b"<!doctype html><html><head><title>shoe</title></head><body>"
                    b'<script type="application/ld+json">'
                    b'{"@type":"https://schema.org/Product","image":"/picture.png"}'
                    b"</script></body></html>"
                ),
            )
        elif self.path == "/private-og":
            self._html(
                f'<meta property="og:image" content="http://127.0.0.1:{self.port}/picture.png">'
                '<meta name="twitter:image" content="/picture.png">'
            )
        elif self.path == "/jpg":
            self._html('<meta property="og:image" content="/picture.jpg">')
        elif self.path == "/lying-jpg":
            self._html('<meta property="og:image" content="/lying.jpg">')
        elif self.path == "/picture.jpg":
            self._bytes(_JPEG, "image/jpg")
        elif self.path == "/lying.jpg":
            self._bytes(_PNG, "image/jpg")
        elif self.path == "/wrong-type":
            self._bytes(_PNG, "text/html")
        elif self.path == "/no-picture":
            self._html("<title>Only words</title>")
        elif self.path == "/picture.png":
            self._bytes(_PNG, "image/png")
        elif self.path == "/model.png":
            self._bytes(_MODEL_PNG, "image/png")
        elif self.path == "/not-image":
            self._bytes(b"<html>not a picture</html>", "image/png")
        else:
            self._reply(404, "text/plain", b"yok")

    def _html(self, head: str) -> None:
        page = f"<!doctype html><html><head>{head}</head><body>shoe</body></html>"
        self._reply(200, "text/html; charset=utf-8", page.encode())

    def _bytes(self, data: bytes, media_type: str) -> None:
        self._reply(200, media_type, data)

    def _reply(self, status: int, media_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return None


@dataclass(frozen=True, slots=True)
class _Site:
    url: str
    port: int


@pytest.fixture
def site() -> Iterator[_Site]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        _, port = cast(tuple[str, int], server.server_address)
        _Handler.port = port
        _Handler.hits = []
        yield _Site(f"http://localhost:{port}", port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


async def _allow(_url: str) -> bool:
    """The fixture site is http on localhost, so tests authorize it
    directly; the gate and https-only rule sit in ``present_items``."""
    return True


@dataclass(frozen=True, slots=True)
class _Pictures:
    pictures: CardPictures
    store: MediaStore

    async def for_cards(
        self,
        cards: Sequence[tuple[str, str | None]],
        authorize: FetchAuthorizer = _allow,
    ) -> list[CardImage | None]:
        return list(await self.pictures.for_cards(cards, authorize))


def _pictures(tmp_path: Path, budget: float = 2.0, allow: bool = True) -> _Pictures:
    store = MediaStore(tmp_path / "maxd.sqlite3", tmp_path / "artifacts" / "media")
    hosts: frozenset[str] = frozenset({"localhost"}) if allow else frozenset()
    pages = WebFetcher(hosts, FetchLimits(budget, budget, MAX_PAGE_BYTES, 3))
    pictures = WebFetcher(hosts, FetchLimits(budget, budget, MAX_PICTURE_BYTES, 3))
    return _Pictures(CardPictures(store, pages, pictures, budget), store)


def _resolve(site: _Site, tmp_path: Path, paths: list[tuple[str, str | None]]) -> list[str | None]:
    """Each card's stored id, or ``None``, for the pages named by their path."""
    found = _pictures(tmp_path)
    cards = [(f"{site.url}{path}", image) for path, image in paths]
    images = asyncio.run(found.for_cards(cards))
    return [image.id if image is not None else None for image in images]


def test_an_og_image_page_gives_a_stored_picture(site: _Site, tmp_path: Path) -> None:
    found = _pictures(tmp_path)
    images = asyncio.run(found.for_cards([(f"{site.url}/og", None)]))
    assert len(images) == 1 and images[0] is not None
    key = images[0].id
    assert key == found.store.id_for(f"{site.url}/picture.png")
    record = found.store.get(key)
    assert record is not None
    assert record.media_type == "image/png"
    assert found.store.path(record).read_bytes() == _PNG


def test_a_json_ld_only_page_gives_a_picture(site: _Site, tmp_path: Path) -> None:
    found = _pictures(tmp_path)
    images = asyncio.run(found.for_cards([(f"{site.url}/jsonld", None)]))
    assert images[0] is not None
    assert images[0].id == found.store.id_for(f"{site.url}/picture.png")


def test_a_private_image_address_is_refused(site: _Site, tmp_path: Path) -> None:
    assert _resolve(site, tmp_path, [("/private-local", None)]) == [None]


def test_a_private_page_is_refused(site: _Site, tmp_path: Path) -> None:
    found = _pictures(tmp_path)
    images = asyncio.run(found.for_cards([("http://169.254.169.254/latest/meta-data/", None)]))
    assert images == [None]


def test_a_slow_page_leaves_its_card_empty_and_the_other_keeps_its_picture(
    site: _Site, tmp_path: Path
) -> None:
    """The slow card ends at the budget; the quick one is not made to wait for it."""
    found = _pictures(tmp_path, budget=2.0)
    images = asyncio.run(found.for_cards([(f"{site.url}/slow", None), (f"{site.url}/og", None)]))
    assert images[0] is None
    assert images[1] is not None


def test_a_model_supplied_image_url_still_wins(site: _Site, tmp_path: Path) -> None:
    found = _pictures(tmp_path)
    images = asyncio.run(found.for_cards([(f"{site.url}/og", f"{site.url}/model.png")]))
    assert images[0] is not None
    record = found.store.get(images[0].id)
    assert record is not None
    assert found.store.path(record).read_bytes() == _MODEL_PNG


def test_a_response_that_is_not_a_picture_is_refused(site: _Site, tmp_path: Path) -> None:
    """The model's non-picture is refused, and the card's page is not
    read as a fallback: it is fetched only when no image_url was given
    (task 626 review)."""
    found = _pictures(tmp_path)
    images = asyncio.run(found.for_cards([(f"{site.url}/og", f"{site.url}/not-image")]))
    assert images == [None]
    assert "/og" not in _Handler.hits
    assert found.store.id_for(f"{site.url}/not-image") is None


def test_an_already_stored_picture_is_not_fetched_again(site: _Site, tmp_path: Path) -> None:
    found = _pictures(tmp_path)
    first = asyncio.run(found.for_cards([(f"{site.url}/og", None)]))
    second = asyncio.run(found.for_cards([(f"{site.url}/og", None)]))
    assert first == second
    assert first[0] is not None
    record = found.store.get(first[0].id)
    assert record is not None
    assert datetime.fromisoformat(record.fetched_at) <= datetime.now(UTC)


def test_a_page_over_the_read_cap_still_gives_its_picture(site: _Site, tmp_path: Path) -> None:
    """The cap bounds the read; the head at its start still names the picture."""
    assert _resolve(site, tmp_path, [("/big", None)])[0] is not None


def test_a_missing_og_image_falls_back_to_the_twitter_image(site: _Site, tmp_path: Path) -> None:
    assert _resolve(site, tmp_path, [("/fallback", None)])[0] is not None


def test_json_ld_in_the_body_gives_a_picture(site: _Site, tmp_path: Path) -> None:
    assert _resolve(site, tmp_path, [("/body-jsonld", None)])[0] is not None


def test_a_picture_with_a_lying_content_type_is_refused(site: _Site, tmp_path: Path) -> None:
    found = _pictures(tmp_path)
    images = asyncio.run(found.for_cards([(f"{site.url}/og", f"{site.url}/wrong-type")]))
    # The model's address is refused; the page is not read as a
    # fallback (task 626 review), so the card shows no picture.
    assert images == [None]
    assert "/og" not in _Handler.hits


def test_a_vanished_picture_file_is_fetched_again(site: _Site, tmp_path: Path) -> None:
    found = _pictures(tmp_path)
    first = asyncio.run(found.for_cards([(f"{site.url}/og", None)]))
    assert first[0] is not None
    record = found.store.get(first[0].id)
    assert record is not None
    found.store.path(record).unlink()
    second = asyncio.run(found.for_cards([(f"{site.url}/og", None)]))
    assert second == first
    healed = found.store.get(first[0].id)
    assert healed is not None
    assert found.store.path(healed).read_bytes() == _PNG


def test_a_private_og_image_falls_back_to_the_twitter_image(site: _Site, tmp_path: Path) -> None:
    """A refused candidate is one candidate lost, not the card's picture."""
    assert _resolve(site, tmp_path, [("/private-og", None)])[0] is not None


def test_a_private_model_image_url_does_not_fall_back_to_the_page(
    site: _Site, tmp_path: Path
) -> None:
    """Task 626 review: with an image_url given, the card's own link is
    never fetched, even when the picture address is refused."""
    found = _pictures(tmp_path)
    images = asyncio.run(
        found.for_cards([(f"{site.url}/og", f"http://127.0.0.1:{site.port}/picture.png")])
    )
    assert images == [None]
    assert "/og" not in _Handler.hits


def test_an_unauthorized_address_is_never_fetched(site: _Site, tmp_path: Path) -> None:
    """Task 626 review: authorize refusing every address (the gate's
    Block/Ask, or http) leaves the card without a picture."""
    found = _pictures(tmp_path)

    async def refuse(_url: str) -> bool:
        return False

    images = asyncio.run(found.for_cards([(f"{site.url}/og", None)], refuse))
    assert images == [None]
    assert _Handler.hits == []
    assert found.store.id_for(f"{site.url}/picture.png") is None


def test_a_jpeg_declared_image_jpg_is_stored_as_jpeg(site: _Site, tmp_path: Path) -> None:
    """Task 626 review: hosts declare the nonstandard ``image/jpg``;
    it counts as ``image/jpeg`` when the bytes agree."""
    found = _pictures(tmp_path)
    images = asyncio.run(found.for_cards([(f"{site.url}/jpg", None)]))
    assert images[0] is not None
    record = found.store.get(images[0].id)
    assert record is not None
    assert record.media_type == "image/jpeg"
    assert found.store.path(record).read_bytes() == _JPEG


def test_png_bytes_declared_image_jpg_are_refused(site: _Site, tmp_path: Path) -> None:
    """Task 626 review: ``image/jpg`` is an alias, not a pass; the
    declared type must still match the sniffed bytes."""
    assert _resolve(site, tmp_path, [("/lying-jpg", None)]) == [None]


def test_a_stored_picture_is_not_served_after_the_gate_refuses(site: _Site, tmp_path: Path) -> None:
    """Task 626 review: the cache is asked after authorize, so a host
    stored under Allow shows nothing once the gate refuses it, and
    nothing is fetched either."""
    found = _pictures(tmp_path)
    first = asyncio.run(found.for_cards([(f"{site.url}/og", None)]))
    assert first[0] is not None
    _Handler.hits = []

    async def refuse(_url: str) -> bool:
        return False

    second = asyncio.run(found.for_cards([(f"{site.url}/og", f"{site.url}/picture.png")], refuse))
    assert second == [None]
    assert _Handler.hits == []


def test_a_refused_picture_candidate_is_not_fetched(site: _Site, tmp_path: Path) -> None:
    """Task 626 review: the page may be allowed while the picture
    candidate it names is refused (its host under Block/Ask); the
    page is read, the candidate is never fetched."""
    found = _pictures(tmp_path)

    async def page_only(url: str) -> bool:
        return url.endswith("/og")

    images = asyncio.run(found.for_cards([(f"{site.url}/og", None)], page_only))
    assert images == [None]
    assert _Handler.hits == ["/og"]
    assert found.store.id_for(f"{site.url}/picture.png") is None
