"""A card's picture: the model's address, or the page's own, fetched and stored.

The model may name ``image_url`` itself; the aria snapshots it reads carry no
image addresses, so when it does not, the page behind the card is read for
an Open Graph, Twitter or JSON-LD Product image (task 626). Every card
resolves at the same time under one budget, and a failure leaves that card
without a picture: a card never fails a reply, and no page text reaches the
reply or the log.

Both the page and the picture go through :class:`maxd.net.fetch.WebFetcher`,
the same guard ``web_fetch`` uses: public addresses only, every redirect
re-checked, the HTML read capped at :data:`MAX_PAGE_BYTES`.
"""

import asyncio
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from maxd.media.head import images_from_html
from maxd.net.fetch import Fetched, FetchLimits, WebFetcher
from maxd.rich_items import CardImage
from maxd.settings import Settings
from maxd.store.media import MediaStore
from maxd.web.documents import decode_body, document_kind

#: One card gets this long for its page and its picture together; all cards share it.
PICTURE_BUDGET_SECONDS = 3.0
#: The most of a page's HTML this resolver reads before parsing its head.
MAX_PAGE_BYTES = 512 * 1024
#: The most a picture may be; a larger one is cut by the fetch and dropped.
MAX_PICTURE_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3

#: One card as the resolver needs it: the page to read and the model's own picture, if any.
type CardSource = tuple[str, str | None]


def _limits(budget_seconds: float, max_bytes: int) -> FetchLimits:
    """The fetch limits of one hop and one whole read under a card's budget."""
    return FetchLimits(
        timeout_seconds=budget_seconds,
        total_timeout_seconds=budget_seconds,
        max_bytes=max_bytes,
        max_redirects=MAX_REDIRECTS,
    )


def _image_media_type(data: bytes) -> str | None:
    """The media type the picture's own bytes declare, else ``None``.

    The bytes decide, never the response header: a page answering ``image/png``
    with HTML is refused rather than stored as a picture.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return "image/avif"
    return None


class CardPictures:
    """Resolves a picture for each card, stores it and returns its id."""

    def __init__(
        self,
        store: MediaStore,
        pages: WebFetcher,
        pictures: WebFetcher,
        budget_seconds: float = PICTURE_BUDGET_SECONDS,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._pages = pages
        self._pictures = pictures
        self._budget_seconds = budget_seconds
        self._now = now

    @classmethod
    def on_this_mac(cls, settings: Settings) -> "CardPictures":
        """The resolver as the engine runs it: the guarded fetch and the media cache."""
        return cls(
            MediaStore(settings.database_path, settings.media_dir),
            WebFetcher(frozenset(), _limits(PICTURE_BUDGET_SECONDS, MAX_PAGE_BYTES)),
            WebFetcher(frozenset(), _limits(PICTURE_BUDGET_SECONDS, MAX_PICTURE_BYTES)),
        )

    async def for_cards(self, cards: Sequence[CardSource]) -> list[CardImage | None]:
        """One entry per card, in order: its stored picture or ``None``."""
        return list(await asyncio.gather(*(self._one(page, picture) for page, picture in cards)))

    async def _one(self, page_url: str, image_url: str | None) -> CardImage | None:
        """One card's picture, or ``None`` on any failure or when the budget runs out."""
        try:
            async with asyncio.timeout(self._budget_seconds):
                # The model's address first; when it cannot be had, the
                # page's own candidates still get their chance.
                candidates = [image_url] if image_url else []
                for address in candidates:
                    stored = await self._try_stored(address)
                    if stored is not None:
                        return stored
                for address in await self._page_images(page_url):
                    if address in candidates:
                        continue
                    stored = await self._try_stored(address)
                    if stored is not None:
                        return stored
                return None
        except Exception:
            # A card's picture is a nicety: a refusal, a timeout, a bad page or
            # a full disk leaves the card as it was and never fails the reply.
            return None

    async def _page_images(self, page_url: str) -> list[str]:
        """The picture addresses the page names, best first.

        A page over the byte cap still answers: the cap bounds the
        read, and the head the parser needs is at its start.
        """
        fetched: Fetched = await self._pages.get(page_url)
        if fetched.status != 200:
            return []
        if document_kind(fetched.media_type, fetched.body[:4096]) != "html":
            return []
        html = decode_body(fetched.body, fetched.charset)
        return await asyncio.to_thread(images_from_html, html, fetched.url)

    async def _try_stored(self, address: str) -> CardImage | None:
        """One candidate's stored picture, or ``None`` when it cannot be had.

        A refused or unreachable candidate (a private host, a DNS
        failure) must not end the card: the next candidate still gets
        its chance. The budget's own timeout is not caught here.
        """
        try:
            return await self._stored(address)
        except TimeoutError:
            raise
        except Exception:
            return None

    async def _stored(self, address: str) -> CardImage | None:
        """The picture at ``address``, stored or already in the cache."""
        key = await asyncio.to_thread(self._store.id_for, address)
        if key is not None:
            return CardImage(kind="media", id=key)
        fetched: Fetched = await self._pictures.get(address)
        if fetched.status != 200 or fetched.truncated:
            return None
        media_type = _image_media_type(fetched.body)
        # Image content types only, and the declared type must be the
        # type the bytes declare: neither alone is trusted.
        if media_type is None or fetched.media_type != media_type:
            return None
        stored = await asyncio.to_thread(
            self._store.save, address, fetched.body, media_type, self._now()
        )
        return CardImage(kind="media", id=stored)
