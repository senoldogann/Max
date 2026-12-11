"""Fold element names and phrases to lowercase ASCII tokens and match them."""

import re
import unicodedata


def fold(text: str) -> str:
    """Lowercase ASCII tokens separated by single spaces ("İptal" -> "iptal")."""
    decomposed = unicodedata.normalize("NFKD", text).replace("ı", "i")
    stripped = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^0-9a-z]+", " ", stripped.casefold()).strip()


def fold_all(phrases: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(fold(phrase) for phrase in phrases)


def compact(text: str) -> str:
    return fold(text).replace(" ", "")


def matches_phrase(name: str, phrases: tuple[str, ...]) -> bool:
    """Whether a folded name contains one of the folded phrases as whole tokens."""
    padded = f" {name} "
    return any(f" {phrase} " in padded for phrase in phrases)


def has_token(name: str, tokens: frozenset[str]) -> bool:
    return any(token in tokens for token in name.split())
