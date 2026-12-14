"""Durable secret-request types shared by the store, the tool and the wire.

No type here carries the secret value. The row, the run events and the
API answers hold only what the card may show (label, reason, site,
kind) and how the request ended; the value exists only in the save
request body and inside the vault seam call.
"""

from dataclasses import dataclass
from typing import Literal, cast

from maxd.approvals.types import DecidedCredentialKind

#: What the owner is being asked for. The card words its title and its
#: secure field from the kind; an unknown kind from a newer engine
#: reads as a password there, so adding a kind never breaks an older app.
type SecretKind = Literal["password", "api_key", "code"]
SECRET_KINDS: tuple[SecretKind, ...] = ("password", "api_key", "code")
type SecretRequestStatus = Literal["pending", "saved", "cancelled", "expired"]
type SecretResolution = Literal["saved", "cancelled", "expired"]

#: Card copy limits, enforced by the tool schema and the store CHECKs'
#: callers alike: the label and the site name the title, the reason is
#: the caption under it.
MAX_SECRET_LABEL = 80
MAX_SECRET_REASON = 240
MAX_SECRET_SITE = 120
#: The longest value the save route accepts. A password, an API key or
#: a code is far shorter; the cap only bounds the request body.
MAX_SECRET_VALUE = 4096


@dataclass(frozen=True, slots=True)
class SecretRequestInput:
    """What the ``request_secret`` tool asked for, before it is a row."""

    run_id: str
    label: str
    reason: str
    site: str
    kind: SecretKind


@dataclass(frozen=True, slots=True)
class SecretRequest:
    """One secret-request row. Never carries the value."""

    id: str
    run_id: str
    label: str
    reason: str
    site: str
    kind: SecretKind
    status: SecretRequestStatus
    #: The vault entry the seam saved the value as; set only when saved.
    entry_ref: str | None
    created_at: str
    decided_at: str | None
    decided_by_device: int | None
    #: How a save was proved, as on approvals (task 215): signed with
    #: the saving device's proof key, or by its bearer alone. A cancel
    #: tightens and always records ``bearer``.
    decided_credential_kind: DecidedCredentialKind | None = None
    #: The run's conversation, so the apps can say which chat a pending
    #: request belongs to. None on rows read without the join.
    conversation_id: str | None = None


@dataclass(frozen=True, slots=True)
class SecretRequested:
    """The run event that puts the card in the chat. No value, ever."""

    request_id: str
    label: str
    reason: str
    site: str
    kind: SecretKind


@dataclass(frozen=True, slots=True)
class SecretResolved:
    """The run event that settles the card. The entry ref is the opaque
    vault ref the model may hold; the value is never in an event."""

    request_id: str
    status: SecretResolution
    entry_ref: str | None = None


@dataclass(frozen=True, slots=True)
class SecretOutcome:
    """What the waiting tool call learns: saved with its entry ref, or
    cancelled, or expired. Never the value."""

    status: SecretResolution
    entry_ref: str | None = None


def kind_of(raw: object) -> SecretKind:
    """Narrow a stored kind; an unknown one fails closed."""
    match raw:
        case "password" | "api_key" | "code":
            return cast(SecretKind, raw)
        case _:
            raise ValueError("Unknown secret kind.")


def status_of(raw: object) -> SecretRequestStatus:
    match raw:
        case "pending" | "saved" | "cancelled" | "expired":
            return cast(SecretRequestStatus, raw)
        case _:
            raise ValueError("Unknown secret request status.")


def resolution_of(raw: object) -> SecretResolution:
    match raw:
        case "saved" | "cancelled" | "expired":
            return cast(SecretResolution, raw)
        case _:
            raise ValueError("Unknown secret resolution.")
