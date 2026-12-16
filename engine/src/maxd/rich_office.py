"""The ``office_file`` result item (task 865 slice 4).

Kept beside :mod:`maxd.rich_items` because that module is at the file-size
limit; the union there joins this type like the mail items. The card names
the file Max made or changed on the Mac; the plain fallback carries the
same words for an app that does not know the type yet.
"""

import unicodedata
from pathlib import Path
from typing import Literal, cast

from pydantic import ConfigDict, Field

from maxd.response_model import ResponseModel

MAX_OFFICE_NAME = 200
MAX_OFFICE_SUMMARY = 200
MAX_OFFICE_FALLBACK_SUMMARY = 80
MAX_OFFICE_PATH = 1024
MAX_OFFICE_OPEN_PATH = 4096

OfficeFormat = Literal["docx", "xlsx", "pptx"]
OfficeAction = Literal["created", "edited", "appended"]

_VERBS: dict[OfficeAction, str] = {
    "created": "Created",
    "edited": "Edited",
    "appended": "Appended to",
}


class OfficeFileItem(ResponseModel):
    """One entry of the stored array: an office file Max wrote (task 865).

    ``path`` is display text: the file's place on the Mac, shortened to
    ``~/...`` under the owner's home, escaped and bounded, so nothing may
    act on it. ``open_path`` is the exact absolute path: the Mac card opens
    the file or shows it in Finder only after checking it against the
    allowed roots, and the iPhone card copies it, because the file itself
    lives on the Mac. A card without it acts on nothing (tasks 887, 889).
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    type: Literal["office_file"]
    fallback: str = Field(default="", max_length=8192)
    name: str = Field(min_length=1, max_length=MAX_OFFICE_NAME)
    format: OfficeFormat
    action: OfficeAction
    summary: str = Field(default="", max_length=MAX_OFFICE_SUMMARY)
    size_bytes: int | None = Field(default=None, ge=0)
    path: str = Field(default="", max_length=MAX_OFFICE_PATH)
    open_path: str = Field(default="", max_length=MAX_OFFICE_OPEN_PATH)


def _bounded(text: str, limit: int) -> str:
    """One card value, bounded like the mail card's: invisible and bidi
    characters read as ``\\uNNNN`` escapes, whitespace collapses, then cut."""
    shown = "".join(
        f"\\u{ord(char):04x}" if unicodedata.category(char)[0] == "C" else char for char in text
    )
    flat = " ".join(shown.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _shortened(path: Path) -> str:
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def office_file_item(
    tool_call_id: str,
    path: Path,
    action: OfficeAction,
    summary: str,
    size_bytes: int | None,
) -> OfficeFileItem:
    """Build the stored entry for one finished office write."""
    name = _bounded(path.name, MAX_OFFICE_NAME)
    shown_path = _bounded(_shortened(path), MAX_OFFICE_PATH)
    clean_summary = _bounded(summary, MAX_OFFICE_SUMMARY)
    # The fallback is searchable and can be read aloud: no home-relative
    # path in it, and a workbook's sheet list stays short there.
    fallback = f"{_VERBS[action]} {name}"
    short_summary = _bounded(summary, MAX_OFFICE_FALLBACK_SUMMARY)
    if short_summary:
        fallback = f"{fallback} — {short_summary}"
    exact = str(path)
    return OfficeFileItem(
        id=tool_call_id,
        type="office_file",
        fallback=fallback,
        name=name,
        format=cast(OfficeFormat, path.suffix.lower().lstrip(".")),
        action=action,
        summary=clean_summary,
        size_bytes=size_bytes,
        path=shown_path,
        open_path=exact if len(exact) <= MAX_OFFICE_OPEN_PATH else "",
    )
