"""Feed item pictures from cited source pages (task 909)."""

import re
from collections.abc import Sequence
from urllib.parse import urlsplit

from maxd.media.pictures import CardPictures
from maxd.net.fetch import FetchAuthorizer
from maxd.rich_items import CardImage
from maxd.settings import Settings

MAX_SOURCE_PAGES = 5
_URL = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
_TRAILING = ".,;:!?"
_CLOSERS = {")": "(", "]": "[", "}": "{"}


def _trim(url: str) -> str:
    while url:
        last = url[-1]
        if last in _TRAILING or (last in _CLOSERS and url.count(last) > url.count(_CLOSERS[last])):
            url = url[:-1]
        else:
            break
    return url


def cited_source_urls(reply: str) -> list[str]:
    """The http(s) links the reply cites, first occurrence first, bounded."""
    found: list[str] = []
    for match in _URL.finditer(reply):
        url = _trim(match.group(0))
        if not url or url in found:
            continue
        try:
            parts = urlsplit(url)
        except ValueError:
            continue
        if parts.scheme not in ("http", "https") or not parts.hostname or len(url) > 2048:
            continue
        found.append(url)
        if len(found) == MAX_SOURCE_PAGES:
            break
    return found


async def _https(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.netloc) and "@" not in parts.netloc


class FeedPictures:
    """Resolves one feed post's picture through the card picture path."""

    def __init__(self, pictures: CardPictures) -> None:
        self._pictures = pictures

    @classmethod
    def on_this_mac(cls, settings: Settings) -> "FeedPictures":
        return cls(CardPictures.on_this_mac(settings))

    async def for_sources(
        self, pages: Sequence[str], authorize: FetchAuthorizer | None = None
    ) -> str | None:
        image: CardImage | None = await self._pictures.for_feed_sources(
            pages, _https if authorize is None else authorize
        )
        return image.id if image is not None else None

    async def for_reply(self, reply: str, authorize: FetchAuthorizer | None = None) -> str | None:
        pages = cited_source_urls(reply)
        return None if not pages else await self.for_sources(pages, authorize)
