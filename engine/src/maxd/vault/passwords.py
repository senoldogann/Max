"""A password Max makes for a new account (task 634).

The model never chooses, sees or records it: Max draws it here, holds it as
a secret from that moment, and keeps it in the vault. Lower case, upper case,
digits and signs are all in it, and the characters that read alike (``l``,
``1``, ``O``, ``0``, ``I``) are left out, so the owner can retype it from a
note when they must.
"""

import secrets

#: How long a made password is.
PASSWORD_LENGTH = 20
#: The classes every made password holds at least one of.
_CLASSES = (
    "abcdefghijkmnopqrstuvwxyz",
    "ABCDEFGHJKLMNPQRSTUVWXYZ",
    "23456789",
    "!@#$%^&*-_=+?",
)
#: Every character a made password is drawn from.
_ALPHABET = "".join(_CLASSES)


def new_password(length: int = PASSWORD_LENGTH) -> str:
    """A fresh password of ``length`` characters, one class each at least.

    ``secrets`` draws every character, so two calls never repeat a value
    by pattern; the one of each class goes in first, and the rest are
    drawn from the whole alphabet, then all are shuffled with ``secrets``.
    """
    if length < len(_CLASSES):
        raise ValueError("a made password needs a character of every class")
    drawn = [secrets.choice(characters) for characters in _CLASSES]
    drawn.extend(secrets.choice(_ALPHABET) for _ in range(length - len(_CLASSES)))
    secrets.SystemRandom().shuffle(drawn)
    return "".join(drawn)


__all__ = ["PASSWORD_LENGTH", "new_password"]
