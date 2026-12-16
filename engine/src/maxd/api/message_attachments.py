"""The attachment half of admitting an owner message, and the limits the engine serves.

Every number comes from ``maxd.attachments.limits`` and ``maxd.attachments.sniff``:
the version answer publishes them for the apps, and the message call enforces
them, so a limit lives in one place (docs/composer-attachments.md, "Limits").
"""

from collections.abc import Sequence

from fastapi import HTTPException

from maxd.api.responses import AttachmentLimitsOut
from maxd.attachments.limits import (
    MAX_IMAGE_BYTES,
    MAX_IMAGE_EDGE,
    MAX_MESSAGE_BYTES,
    MAX_MESSAGE_PDF_PAGES,
    MAX_PDF_BYTES,
    MAX_PDF_PAGES,
    MAX_PER_MESSAGE,
    MAX_TEXT_BYTES,
    MAX_UPLOAD_BYTES,
    MAX_VIDEO_BYTES,
)
from maxd.attachments.message_limits import MessageTooLarge, MessageTooManyPages
from maxd.attachments.sniff import IMAGE_MEDIA_TYPES, TEXT_MEDIA_TYPES, VIDEO_MEDIA_TYPES
from maxd.attachments.support import attachment_rejection
from maxd.settings import ProviderName
from maxd.store.attachments import AttachmentStore, AttachmentUnavailable

UNAVAILABLE = "This attachment is not available."

#: The stable machine codes a refused send carries in its detail
#: beside the sentence (task 672), so the share drain tells a
#: provider refusal from an unavailable attachment without matching
#: the English. The 413s already carry their ``attachment_*`` codes.
PROVIDER_REFUSED = "provider_refused"
UNAVAILABLE_CODE = "unavailable"


def unavailable_error() -> HTTPException:
    """The 422 an unclaimable attachment answers, coded (task 672)."""
    return HTTPException(422, {"code": UNAVAILABLE_CODE, "error": UNAVAILABLE})


def attachment_limits() -> AttachmentLimitsOut:
    """The limits ``GET /v1/version`` publishes beside the ``attachments`` feature."""
    return AttachmentLimitsOut(
        max_per_message=MAX_PER_MESSAGE,
        max_message_bytes=MAX_MESSAGE_BYTES,
        max_message_pdf_pages=MAX_MESSAGE_PDF_PAGES,
        max_upload_bytes=MAX_UPLOAD_BYTES,
        image_max_edge_px=MAX_IMAGE_EDGE,
        image_max_bytes=MAX_IMAGE_BYTES,
        image_media_types=list(IMAGE_MEDIA_TYPES),
        pdf_max_bytes=MAX_PDF_BYTES,
        pdf_max_pages=MAX_PDF_PAGES,
        text_max_bytes=MAX_TEXT_BYTES,
        text_suffixes=sorted(TEXT_MEDIA_TYPES),
        video_max_bytes=MAX_VIDEO_BYTES,
        video_media_types=list(VIDEO_MEDIA_TYPES),
    )


def too_large_for_one_message(error: MessageTooLarge | MessageTooManyPages) -> HTTPException:
    """The 413 a message over a per-message total answers, with the real limit."""
    match error:
        case MessageTooLarge(total_bytes=total, limit_bytes=limit):
            return HTTPException(
                413, {"code": "attachment_message_too_large", "limit_bytes": limit, "bytes": total}
            )
        case MessageTooManyPages(pages=pages, limit_pages=limit):
            return HTTPException(
                413,
                {"code": "attachment_message_too_many_pages", "limit_pages": limit, "pages": pages},
            )


def refuse_unsendable(
    store: AttachmentStore,
    provider: ProviderName,
    conversation_id: str,
    attachment_ids: Sequence[str],
) -> None:
    """Refuse attachments this chat cannot claim or this provider cannot read.

    Runs before the run is created, so a refused message starts nothing and
    stores nothing. The claim, and the per-message totals, are checked again
    inside the message's own transaction.
    """
    if not attachment_ids:
        return
    try:
        records = store.claimable(conversation_id, attachment_ids)
    except AttachmentUnavailable:
        raise unavailable_error() from None
    except (MessageTooLarge, MessageTooManyPages) as error:
        raise too_large_for_one_message(error) from None
    rejection = attachment_rejection(provider, [row.kind for row in records])
    if rejection is not None:
        raise HTTPException(422, {"code": PROVIDER_REFUSED, "error": rejection})
