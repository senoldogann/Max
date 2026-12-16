"""Test-only reference for a proposed MaxAgent release receipt (task 254).

Never used by the installer, launcher or daemon. Checking a signed statement
does not measure any executable, grant any authority or establish child identity.
"""

from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

_ARCHITECTURES = {"arm64": 1, "x86_64": 2}


class ReceiptRejected(ValueError):
    """The synthetic receipt does not match the independently expected release."""


@dataclass(frozen=True)
class ReceiptIdentity:
    arch: str
    key_generation: int
    release: int
    build: bytes
    cdhash: bytes
    runtime: bytes

    def encode(self) -> bytes:
        architecture = _ARCHITECTURES.get(self.arch)
        if architecture is None:
            raise ReceiptRejected("unsupported release architecture")
        if not 0 < self.key_generation < 1 << 32 or not 0 < self.release < 1 << 64:
            raise ReceiptRejected("invalid key generation or release number")
        for value, width in ((self.build, 32), (self.cdhash, 20), (self.runtime, 32)):
            if len(value) != width or not any(value):
                raise ReceiptRejected("invalid release digest")
        return (
            b"MaxAgent.release"
            + bytes((1, 1, architecture, 0))  # Format, algorithm, slice, reserved.
            + self.key_generation.to_bytes(4, "big")
            + self.release.to_bytes(8, "big")
            + self.build
            + self.cdhash
            + self.runtime
        )


def verify_fixture(
    payload: bytes, signature: bytes, *, expected: ReceiptIdentity, trusted_point: bytes
) -> None:
    """Compare exact bytes; neither the pin nor the expectation comes from the payload."""
    if payload != expected.encode():
        raise ReceiptRejected("unexpected release statement")
    if len(trusted_point) != 65 or trusted_point[0] != 4:
        raise ReceiptRejected("expected an uncompressed P-256 public point")
    if not 8 <= len(signature) <= 72:
        raise ReceiptRejected("wrong signature size")
    try:
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), trusted_point)
        key.verify(signature, payload, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError) as error:
        raise ReceiptRejected("invalid signature or pin") from error
