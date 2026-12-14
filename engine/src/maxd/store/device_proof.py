"""Device proof helpers: strict keys, canonical bytes, signature checks.

The wire forms come from ``docs/device-proof.md``: a P-256 public key as
DER SubjectPublicKeyInfo in base64url without padding, a 32-byte nonce the
same way, and an ECDSA P-256 SHA-256 DER signature over the canonical
bytes. Decoding here is strict on purpose: anything that is not exactly
that form is rejected, never repaired.
"""

import base64
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_der_public_key,
)

from maxd.store.device_status import is_active

#: A policy challenge lives this long; the client fetches a fresh one per edit.
CHALLENGE_TTL_SECONDS = 120
_NONCE_BYTES = 32
_B64URL = re.compile(r"[A-Za-z0-9_-]+")


def decode_base64url(value: str) -> bytes:
    """Decode strict base64url without padding; anything else is a failure."""
    if not value or "=" in value or _B64URL.fullmatch(value) is None or len(value) % 4 == 1:
        raise ValueError("not strict base64url without padding")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def encode_base64url(raw: bytes) -> str:
    """Encode bytes as base64url without padding."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def decode_proof_public_key(value: str) -> bytes:
    """Decode an enrolled proof key, requiring a canonical P-256 SPKI.

    The DER must round-trip through ``cryptography`` exactly, so a key
    with trailing bytes or a non-P-256 curve is refused.
    """
    der = decode_base64url(value)
    try:
        key = load_der_public_key(der)
    except ValueError as error:
        raise ValueError("not a DER public key") from error
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("not a P-256 public key")
    if key.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo) != der:
        raise ValueError("not a canonical P-256 SPKI")
    return der


def canonical_proof_bytes(
    device_id: int,
    target: str,
    old: str,
    new: str,
    revision: str,
    purpose: str,
    nonce: str,
) -> bytes:
    """The exact bytes a device signs for one loosening (section 3)."""
    lines = [
        "device-proof/v1",
        str(device_id),
        target,
        old,
        new,
        revision,
        purpose,
        nonce,
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def canonical_policy_bytes(
    device_id: int,
    category: str,
    old: str,
    new: str,
    revision: int,
    nonce: str,
) -> bytes:
    """The exact bytes a device signs for a policy loosening (section 3)."""
    return canonical_proof_bytes(
        device_id, f"policy:{category}", old, new, str(revision), "policy", nonce
    )


def verify_proof_signature(public_key_der: bytes, signature: str, canonical: bytes) -> bool:
    """True only when the DER signature verifies over exactly these bytes."""
    try:
        raw_signature = decode_base64url(signature)
        key = load_der_public_key(public_key_der)
    except ValueError:
        return False
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        return False
    try:
        key.verify(raw_signature, canonical, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        return False
    return True


def new_challenge_id() -> str:
    """A random challenge id, opaque to the client."""
    return secrets.token_urlsafe(24)


def new_nonce() -> str:
    """A fresh 32-byte nonce in base64url without padding."""
    return encode_base64url(secrets.token_bytes(_NONCE_BYTES))


class DeviceProofError(RuntimeError):
    """A loosening proof failed; the reason stays in the log, never the client."""


@dataclass(frozen=True, slots=True)
class DeviceProof:
    """The proof a loosening PATCH carries: whose challenge, whose signature."""

    device_id: int
    challenge_id: str
    signature: str


def _enrolled_key(connection: sqlite3.Connection, device_id: int) -> bytes:
    """The device's enrolled P-256 key, decoded strictly.

    A revoked or still-pending device has no usable key: the pending
    row keeps its key until allow, but it cannot sign until then.
    """
    key_row = cast(
        "tuple[str | None, str | None, float | None] | None",
        connection.execute(
            "SELECT proof_public_key, revoked_at, pending_until FROM devices WHERE id = ?",
            (device_id,),
        ).fetchone(),
    )
    if key_row is None:
        raise DeviceProofError("device has no enrolled proof key")
    key, revoked_at, pending_until = key_row
    if revoked_at is not None:
        raise DeviceProofError("device is revoked")
    if not is_active(pending_until, revoked_at):
        raise DeviceProofError("device is still pending")
    if key is None:
        raise DeviceProofError("device has no enrolled proof key")
    try:
        return decode_proof_public_key(key)
    except ValueError:
        raise DeviceProofError("stored proof key is unreadable") from None


def verify_and_consume_proof(
    connection: sqlite3.Connection,
    proof: DeviceProof,
    target: str,
    old: str,
    new: str,
    revision: str,
    purpose: str,
) -> None:
    """Check the challenge and the signature, then consume the challenge.

    Call inside a BEGIN IMMEDIATE transaction, with the target, diff,
    revision and purpose derived from the route and the stored state.
    Any failure raises DeviceProofError and writes nothing. The clock is
    read here, inside the transaction, so the expiry check and
    ``consumed_at`` share one fresh value instead of a caller-side time.
    """
    now = datetime.now(UTC)
    row = cast(
        "tuple[int, str, float, float | None] | None",
        connection.execute(
            "SELECT device_id, nonce, expires_at, consumed_at FROM policy_challenges"
            " WHERE challenge_id = ?",
            (proof.challenge_id,),
        ).fetchone(),
    )
    if row is None:
        raise DeviceProofError("unknown challenge")
    challenge_device, nonce, expires_at, consumed_at = row
    if challenge_device != proof.device_id:
        raise DeviceProofError("challenge belongs to another device")
    if consumed_at is not None:
        raise DeviceProofError("challenge already consumed")
    if expires_at <= now.timestamp():
        raise DeviceProofError("challenge expired")
    der = _enrolled_key(connection, proof.device_id)
    canonical = canonical_proof_bytes(proof.device_id, target, old, new, revision, purpose, nonce)
    if not verify_proof_signature(der, proof.signature, canonical):
        raise DeviceProofError("signature does not verify")
    connection.execute(
        "UPDATE policy_challenges SET consumed_at = ? WHERE challenge_id = ?",
        (now.timestamp(), proof.challenge_id),
    )
