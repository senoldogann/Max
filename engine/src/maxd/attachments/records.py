"""The typed shapes of an attachment, as the store and the prompt see them."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

#: What the bytes are: a JPEG or PNG image, a PDF, a UTF-8 text file, or an
#: MP4/QuickTime video (task 574). A video is stored and shown back to the
#: owner; no provider receives its bytes, only a fenced stub.
AttachmentKind = Literal["image", "pdf", "text", "video"]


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


class StagedBody(Protocol):
    """One streamed upload on disk, as validation reads it.

    The body is never held whole unless its kind's limit bounds it: a
    video (200 MiB) is sniffed from its first bytes and published
    file-to-file, so only :meth:`prefix` and :meth:`publish` touch it.
    """

    @property
    def byte_size(self) -> int: ...

    @property
    def sha256(self) -> str: ...

    def prefix(self, size: int) -> bytes:
        """The first ``size`` bytes (fewer at end of file), for sniffing."""
        ...

    def read_all(self) -> bytes:
        """The whole body; only for kinds whose limit already bounds it."""
        ...

    def publish(self) -> Path:
        """A synced temporary file holding the body, ready to rename.

        Ownership passes to the caller, who renames it into place or
        unlinks it; the stage no longer deletes it.
        """
        ...


@dataclass(frozen=True, slots=True)
class PreparedAttachment:
    """One upload after validation: what the store writes and records.

    Exactly one of ``data`` and ``staged_path`` carries the stored bytes:
    ``data`` for the kinds validation holds in memory (an image with its
    metadata removed, a bounded PDF or text file), ``staged_path`` for a
    video, whose synced temporary file the store renames into place
    without the bytes ever entering memory.
    """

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
    #: The stored size in bytes, whichever carrier holds them.
    byte_size: int
    data: bytes | None = None
    staged_path: Path | None = None


@dataclass(frozen=True, slots=True)
class PromptAttachment:
    """One attachment as a provider call sees it.

    ``data`` is null when this run does not send the content: a file from an
    earlier message, whose content went with that message's run, a row
    whose file is gone, or a video, whose bytes no provider ever receives.
    The prompt then carries a fenced stub naming the file and its id instead
    of the blocks, so the model knows it existed.
    """

    id: str
    kind: AttachmentKind
    name: str
    media_type: str
    byte_size: int
    data: bytes | None
