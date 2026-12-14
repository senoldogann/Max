"""Device-authenticated reads of a fetched card picture (docs/rich-replies.md).

The app asks for a card's media id, never the third-party address: the URL
stays in the engine, so a card cannot become a tracking pixel on the phone.
The row's own media type is served with ``nosniff``, and a picture that is
gone answers the same 404 as one that never existed.
"""

from fastapi import APIRouter, HTTPException, Response

from maxd.store.media import MediaStore

_NOT_FOUND = "media not found"
#: A picture is private to the device pair and may be kept a day by the app.
_CACHE_CONTROL = "private, max-age=86400"


def register_media(router: APIRouter, store: MediaStore) -> None:
    """Register the card picture route on a protected router."""

    @router.get("/v1/media/{media_id}")
    def get_media(media_id: str) -> Response:
        record = store.get(media_id)
        if record is None:
            raise HTTPException(404, _NOT_FOUND)
        try:
            data = store.path(record).read_bytes()
        except FileNotFoundError:
            raise HTTPException(404, _NOT_FOUND) from None
        return Response(
            data,
            media_type=record.media_type,
            headers={
                "Cache-Control": _CACHE_CONTROL,
                "X-Content-Type-Options": "nosniff",
            },
        )
