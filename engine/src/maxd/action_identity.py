"""The non-secret attributes that must not change after a tool gate."""

from dataclasses import dataclass

TARGET_CHANGED = "The page changed while waiting for approval; look again."
DESKTOP_TARGET_CHANGED = "The Mac control changed while waiting for approval; look again."


@dataclass(frozen=True, slots=True)
class ActionIdentity:
    surface: str
    role: str | None
    name: str | None
    fields: tuple[str, ...]


def matches_identity(approved: ActionIdentity, current: ActionIdentity) -> bool:
    return approved == current
