"""Dormant Google capability declarations and a pure fixture projection.

This is not a connector registry, grant store or authorization check. Before
any use, a separate reviewed runtime must bind the exact scope to the verified
account, verify owner selection (trusted Picker for files), disclose the model
destination and enforce revocation, redaction and retention. Gmail also needs
restricted-data review. Nothing here accesses any of those facilities.
"""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from typing import Final, Literal

type Operation = Literal["gmail_thread_read", "drive_file_metadata", "docs_excerpt"]
type Selection = Literal["owner_selected_thread", "owner_picked_file"]
type ServiceScope = Literal[
    "https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/drive.file"
]
type Provider = Literal["claude-subscription"]

GMAIL_READ_SCOPE: Final = "https://www.googleapis.com/auth/gmail.readonly"
PICKED_FILE_SCOPE: Final = "https://www.googleapis.com/auth/drive.file"
CLAUDE_SUBSCRIPTION: Final = "claude-subscription"
DOCS_EXCERPT_MAX_CHARS = 8_000


@dataclass(frozen=True, slots=True)
class GoogleReadCapability:
    operation: Operation
    service_scope: ServiceScope
    selection: Selection
    fields: tuple[str, ...]
    max_chars: int | None
    provider: Provider = field(init=False, default=CLAUDE_SUBSCRIPTION)


GOOGLE_READ_CAPABILITIES = (
    GoogleReadCapability(
        "gmail_thread_read", GMAIL_READ_SCOPE, "owner_selected_thread", ("plain_text",), None
    ),
    GoogleReadCapability(
        "drive_file_metadata",
        PICKED_FILE_SCOPE,
        "owner_picked_file",
        ("name", "mime_type", "modified_time", "size"),
        None,
    ),
    GoogleReadCapability(
        "docs_excerpt",
        PICKED_FILE_SCOPE,
        "owner_picked_file",
        ("excerpt",),
        DOCS_EXCERPT_MAX_CHARS,
    ),
)


@dataclass(frozen=True, slots=True, repr=False)
class DriveMetadata:
    """Fixed, untrusted model-facing fields. Not proof that a file was picked."""

    name: str
    mime_type: str
    modified_time: str
    size: int | None


class DriveMetadataError(ValueError):
    """Fixed failure without revealing data from the response."""


_MIME_TYPE = re.compile(
    r"[a-z0-9][a-z0-9!#$&^_.+-]{0,62}/[a-z0-9][a-z0-9!#$&^_.+-]{0,62}", re.I | re.ASCII
)
_NON_FILES = frozenset(
    {
        "application/vnd.google-apps.folder",
        "application/vnd.google-apps.shortcut",
        "application/vnd.google-apps.drive-sdk",
    }
)
_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,9})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
_INT64 = re.compile(r"0|[1-9][0-9]{0,18}")
_INVALID = "Invalid Google Drive file metadata."


class _NameText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _one_line(value: str) -> str:
    separated = value.replace("\u2028", " ").replace("\u2029", " ")
    return "".join(ch for ch in separated if not unicodedata.category(ch).startswith("C"))


def _name(value: object) -> str:
    if not isinstance(value, str) or len(value) > 1024:
        raise DriveMetadataError(_INVALID)
    # Remove control characters before stripping markup, including markup
    # split by a control character. Repeat after parsing because entities
    # can introduce separators, controls or literal angle brackets.
    safe = _one_line(value)
    parser = _NameText()
    try:
        parser.feed(safe)
        parser.close()
    except (AssertionError, ValueError):
        raise DriveMetadataError(_INVALID) from None
    name = _one_line("".join(parser.parts)).replace("<", "").replace(">", "").strip()
    if not name or len(name) > 255:
        raise DriveMetadataError(_INVALID)
    return name


def _mime_type(value: object) -> str:
    if not isinstance(value, str) or len(value) > 127 or _MIME_TYPE.fullmatch(value) is None:
        raise DriveMetadataError(_INVALID)
    if value.lower() in _NON_FILES:
        raise DriveMetadataError(_INVALID)
    return value


def _modified_time(value: object) -> str:
    if not isinstance(value, str) or len(value) > 35 or _TIMESTAMP.fullmatch(value) is None:
        raise DriveMetadataError(_INVALID)
    try:
        datetime.fromisoformat(value)
    except ValueError:
        raise DriveMetadataError(_INVALID) from None
    return value


def _size(response: Mapping[str, object]) -> int | None:
    if "size" not in response:
        return None
    value = response["size"]
    if not isinstance(value, str) or len(value) > 19 or _INT64.fullmatch(value) is None:
        raise DriveMetadataError(_INVALID)
    count = int(value)
    if count > 2**63 - 1:
        raise DriveMetadataError(_INVALID)
    return count


def project_drive_metadata(response: Mapping[str, object]) -> DriveMetadata:
    """Project a decoded files.get fixture without retaining unknown fields."""
    return DriveMetadata(
        name=_name(response.get("name")),
        mime_type=_mime_type(response.get("mimeType")),
        modified_time=_modified_time(response.get("modifiedTime")),
        size=_size(response),
    )
