"""A card's picture: the model's address, the page's own, else the site's icon.

The model may name ``image_url`` itself; the aria snapshots it reads carry no
image addresses, so when it does not, the page behind the card is read for
an Open Graph, Twitter or JSON-LD Product image (task 626), else the site's
icon (task 882). Every card
resolves at the same time under one budget, and a failure leaves that card
without a picture: a card never fails a reply, and no page text reaches the
reply or the log.

Both the page and the picture go through :class:`maxd.net.fetch.WebFetcher`,
the same guard ``web_fetch`` uses: public addresses only, every redirect
re-checked, the HTML read capped at :data:`MAX_PAGE_BYTES`. The caller
authorizes every address before it is fetched (task 626 review): the
permission gate and the https-only rule live there, so a refused host —
the page, a candidate picture, or a redirect target — is never fetched
and the card simply shows without a picture.
"""

import asyncio
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from maxd.media.head import images_from_html, social_images_from_html
from maxd.media.icons import default_touch_icon, icons_from_html
from maxd.net.fetch import FetchAuthorizer, Fetched, FetchLimits, WebFetcher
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
#: The most cited pages one feed picture checks, in citation order.
MAX_FEED_PAGES = 5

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


def _head_candidates(html: str, page_url: str) -> list[str]:
    """The item's own pictures a page names, then the site's icons it names."""
    return [*images_from_html(html, page_url), *icons_from_html(html, page_url)]


def _unique(addresses: list[str]) -> list[str]:
    """``addresses`` with repeats dropped, first place kept."""
    return list(dict.fromkeys(addresses))


def _icon_candidates(html: str, page_url: str) -> list[str]:
    """The page's own icons, then its root touch icon."""
    root = default_touch_icon(page_url)
    return [*icons_from_html(html, page_url), *([root] if root else [])]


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

    async def for_cards(
        self, cards: Sequence[CardSource], authorize: FetchAuthorizer
    ) -> list[CardImage | None]:
        """One entry per card, in order: its stored picture or ``None``.

        ``authorize`` is asked about every address before it is
        fetched; a refused address is skipped like a failed one.
        """
        return list(
            await asyncio.gather(*(self._one(page, picture, authorize) for page, picture in cards))
        )

    async def for_feed_sources(
        self, pages: Sequence[str], authorize: FetchAuthorizer
    ) -> CardImage | None:
        """The first cited page's og/twitter picture, else the top page's site icon."""
        try:
            async with asyncio.timeout(self._budget_seconds):
                top: tuple[str, str] | None = None
                for index, page_url in enumerate(pages[:MAX_FEED_PAGES]):
                    try:
                        page = await self._page_html(page_url, authorize)
                    except TimeoutError:
                        raise
                    except Exception:
                        page = None
                    if page is None:
                        continue
                    html, final_url = page
                    if index == 0:
                        top = page
                    addresses = await asyncio.to_thread(social_images_from_html, html, final_url)
                    for address in _unique(addresses):
                        stored = await self._try_stored(address, authorize)
                        if stored is not None:
                            return stored
                if pages:
                    page_url = pages[0]
                    if top is not None:
                        html, final_url = top
                        icons = await asyncio.to_thread(_icon_candidates, html, final_url)
                    else:
                        root = default_touch_icon(page_url)
                        icons = [root] if root else []
                    for address in _unique(icons):
                        stored = await self._try_stored(address, authorize)
                        if stored is not None:
                            return stored
                return None
        except Exception:
            return None

    async def _one(
        self, page_url: str, image_url: str | None, authorize: FetchAuthorizer
    ) -> CardImage | None:
        """One card's picture, or ``None`` on any failure or when the budget runs out."""
        try:
            async with asyncio.timeout(self._budget_seconds):
                for address in await self._candidates(page_url, image_url, authorize):
                    stored = await self._try_stored(address, authorize)
                    if stored is not None:
                        return stored
                return None
        except Exception:
            # A card's picture is a nicety: a refusal, a timeout, a bad page or
            # a full disk leaves the card as it was and never fails the reply.
            return None

    async def _candidates(
        self, page_url: str, image_url: str | None, authorize: FetchAuthorizer
    ) -> list[str]:
        """Every address worth trying for one card, best first (task 882).

        The item's own picture, then the site's icons, then the root
        touch icon, also tried when the page cannot be read. With an
        ``image_url`` the page itself is never read (task 626 review).
        """
        root_icon = default_touch_icon(page_url)
        fallback = [root_icon] if root_icon else []
        if image_url:
            return _unique([image_url, *fallback])
        try:
            found = await self._page_candidates(page_url, authorize)
        except TimeoutError:
            raise
        except Exception:
            found = []
        return _unique([*found, *fallback])

    async def _page_html(self, page_url: str, authorize: FetchAuthorizer) -> tuple[str, str] | None:
        """The page's decoded HTML and final address, or ``None``."""
        fetched: Fetched = await self._pages.get(page_url, authorize)
        if fetched.status != 200:
            return None
        if document_kind(fetched.media_type, fetched.body[:4096]) != "html":
            return None
        return decode_body(fetched.body, fetched.charset), fetched.url

    async def _page_candidates(self, page_url: str, authorize: FetchAuthorizer) -> list[str]:
        """The picture addresses the page names, then its icons, best first.

        A page over the byte cap still answers: the cap bounds the
        read, and the head the parser needs is at its start.
        """
        page = await self._page_html(page_url, authorize)
        if page is None:
            return []
        html, final_url = page
        return await asyncio.to_thread(_head_candidates, html, final_url)

    async def _try_stored(self, address: str, authorize: FetchAuthorizer) -> CardImage | None:
        """One candidate's stored picture, or ``None`` when it cannot be had.

        A refused or unreachable candidate (a private host, a DNS
        failure) must not end the card: the next candidate still gets
        its chance. The budget's own timeout is not caught here.
        """
        try:
            # Asked before the cache too: a host the gate now refuses
            # does not show its earlier picture either.
            if not await authorize(address):
                return None
            return await self._stored(address, authorize)
        except TimeoutError:
            raise
        except Exception:
            return None

    async def _stored(self, address: str, authorize: FetchAuthorizer) -> CardImage | None:
        """The picture at ``address``, stored or already in the cache."""
        key = await asyncio.to_thread(self._store.id_for, address)
        if key is not None:
            return CardImage(kind="media", id=key)
        fetched: Fetched = await self._pictures.get(address, authorize)
        if fetched.status != 200 or fetched.truncated:
            return None
        media_type = _image_media_type(fetched.body)
        # Image content types only, and the declared type must be the
        # type the bytes declare: neither alone is trusted. Some
        # hosts declare the nonstandard ``image/jpg`` for a JPEG; it
        # counts as ``image/jpeg`` and still has to match the bytes.
        declared = "image/jpeg" if fetched.media_type == "image/jpg" else fetched.media_type
        if media_type is None or declared != media_type:
            return None
        stored = await asyncio.to_thread(
            self._store.save, address, fetched.body, media_type, self._now()
        )
        return CardImage(kind="media", id=stored)
