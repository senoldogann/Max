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

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_der_public_key,
)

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


def canonical_policy_bytes(
    device_id: int,
    category: str,
    old: str,
    new: str,
    revision: int,
    nonce: str,
) -> bytes:
    """The exact bytes a device signs for a policy loosening (section 3)."""
    lines = [
        "device-proof/v1",
        str(device_id),
        f"policy:{category}",
        old,
        new,
        str(revision),
        "policy",
        nonce,
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def verify_proof_signature(public_key_der: bytes, signature: str, canonical: bytes) -> bool:
    """True only when the DER signature verifies over exactly these bytes."""
    try:
        raw_signature = decode_base64url(signature)
        key = load_der_public_key(public_key_der)
    except ValueError:
        return False
    if not isinstance(key, ec.EllipticCurvePublicKey):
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
