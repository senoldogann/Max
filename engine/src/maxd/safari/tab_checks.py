"""Pure checks the Safari desk makes: a run's marker, where its tab stands
among the window's others, and what the page script answered (task 634)."""

import hashlib
import json
import secrets
from typing import NoReturn

from pydantic import BaseModel, ValidationError

from maxd.safari.osascript import PageRule, SafariError
from maxd.safari.types import ForeignReply


def new_token() -> str:
    """A new marker for a run's tab."""
    return secrets.token_hex(16)


def tab_layout(tab: int, tabs: tuple[str, ...]) -> str:
    """A digest of where a run's tab stands among its window's other tabs.

    Closing, adding or moving a tab before it, or anything that shifts
    its index, changes it. Kept as a digest, so the addresses of the
    owner's other tabs are never kept.
    """
    others = [url for index, url in enumerate(tabs, start=1) if index != tab]
    return hashlib.sha256(json.dumps([tab, len(tabs), others]).encode()).hexdigest()


def no_page() -> NoReturn:
    raise SafariError(
        "Max does not read or act on the page of this Safari tab (the tab shows "
        "no page): open another with safari_open.",
        "refused_page",
    )


def says_foreign(said: str) -> bool:
    """Whether the page script said the tab does not carry the run's marker."""
    try:
        return ForeignReply.model_validate(json.loads(said)).foreign
    except (ValueError, ValidationError):
        return False


def own_address_allowed(url: str, rule: PageRule) -> None:
    """Refuse what a document says of itself when its own address is not allowed."""
    refusal = rule(url)
    if refusal is not None:
        raise SafariError(
            f"Max does not read or act on the page of this Safari tab ({refusal}): "
            "open another with safari_open.",
            "refused_page",
        )


def parsed_reply[Reply: BaseModel](model: type[Reply], said: str) -> Reply:
    """The page script's answer as ``model``; one that is not is an error."""
    try:
        return model.model_validate(json.loads(said))
    except (ValueError, ValidationError) as error:
        raise SafariError(
            "The page answered Max's script with something it could not read.",
            "unreadable",
        ) from error


__all__ = [
    "new_token",
    "no_page",
    "own_address_allowed",
    "parsed_reply",
    "says_foreign",
    "tab_layout",
]
