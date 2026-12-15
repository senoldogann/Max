"""The limits one message's files must meet together.

Each file passed its own kind's limits when it was uploaded. A message may
still carry more than a run can send: five 20 MiB PDFs, or two 100-page PDFs
that the provider refuses in one request. Videos total apart (task 574):
no provider receives their bytes, so one 200 MiB video rides beside the
20 MiB of files a run does send, and the videos together stay within their
own 200 MiB. The totals are checked before the message is stored and again
inside the transaction that claims the files, so a refused message stores
nothing and starts no run.
"""

from collections.abc import Sequence

from maxd.attachments.limits import (
    MAX_MESSAGE_BYTES,
    MAX_MESSAGE_PDF_PAGES,
    MAX_MESSAGE_VIDEO_BYTES,
)
from maxd.attachments.records import AttachmentRecord


class MessageTooLarge(Exception):
    """The message's files are over the per-message byte total."""

    def __init__(self, total_bytes: int, limit_bytes: int) -> None:
        super().__init__(f"attachments total {total_bytes} bytes, over {limit_bytes}")
        self.total_bytes = total_bytes
        self.limit_bytes = limit_bytes


class MessageTooManyPages(Exception):
    """The message's PDFs are over the per-message page total."""

    def __init__(self, pages: int, limit_pages: int) -> None:
        super().__init__(f"PDFs total {pages} pages, over {limit_pages}")
        self.pages = pages
        self.limit_pages = limit_pages


def check_message_totals(records: Sequence[AttachmentRecord]) -> None:
    """Raise when ``records`` together pass a byte total or the PDF page total.

    The byte total the error names is the one that was passed: the videos'
    own, or the other files'.
    """
    video_bytes = sum(record.byte_size for record in records if record.kind == "video")
    if video_bytes > MAX_MESSAGE_VIDEO_BYTES:
        raise MessageTooLarge(video_bytes, MAX_MESSAGE_VIDEO_BYTES)
    total_bytes = sum(record.byte_size for record in records if record.kind != "video")
    if total_bytes > MAX_MESSAGE_BYTES:
        raise MessageTooLarge(total_bytes, MAX_MESSAGE_BYTES)
    pages = sum(record.page_count for record in records if record.page_count is not None)
    if pages > MAX_MESSAGE_PDF_PAGES:
        raise MessageTooManyPages(pages, MAX_MESSAGE_PDF_PAGES)
