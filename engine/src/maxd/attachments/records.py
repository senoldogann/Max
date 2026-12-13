"""The typed shapes of an attachment, as the store and the prompt see them."""

from dataclasses import dataclass
from typing import Literal

#: What the bytes are: a JPEG or PNG image, a PDF, or a UTF-8 text file.
AttachmentKind = Literal["image", "pdf", "text"]


@dataclass(frozen=True, slots=True)
class AttachmentRecord:
    """One stored attachment row; ``message_id`` is null until a message claims it."""

    id: str
    conversation_id: str
    message_id: str | None
    kind: AttachmentKind
    name: str
    media_type: str
    byte_size: int
    sha256: str
    width: int | None
    height: int | None
    #: A PDF's page count; null for every other kind.
    page_count: int | None
    created_at: str


@dataclass(frozen=True, slots=True)
class PreparedAttachment:
    """One upload after validation: what the store writes and records."""

    key: str
    conversation_id: str
    name: str
    kind: AttachmentKind
    media_type: str
    width: int | None
    height: int | None
    page_count: int | None
    #: The bytes as received, hashed for the replay check.
    raw_sha256: str
    #: What is stored: the same bytes, or an image with its metadata removed.
    data: bytes


@dataclass(frozen=True, slots=True)
class PromptAttachment:
    """One attachment as a provider call sees it.

    ``data`` is null when this run does not send the content: a file from an
    earlier message, whose content went with that message's run, or a row
    whose file is gone. The prompt then carries a fenced stub naming the file
    and its id instead of the blocks, so the model knows it existed.
    """

    id: str
    kind: AttachmentKind
    name: str
    media_type: str
    byte_size: int
    data: bytes | None
