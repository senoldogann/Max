"""Cross-platform signing vectors, not a way to authorize a process (task 254)."""

import hashlib
import unittest
from dataclasses import replace
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from max_agent_receipt import ReceiptIdentity, ReceiptRejected, verify_fixture

# Public point from a discarded synthetic key, independent of the receipt bytes.
TEST_PIN = bytes.fromhex(
    "047fa97c0180fcc98e9a5f907079c545f738783951146a526a813398130b39b8a0"
    "9c2ef13e7cdc92ea34849c3800c4e3e00670db33b1fa00034e754fb51c2614e5"
)
VECTORS = Path(__file__).with_name("max_agent_receipt_vectors.txt")


def identity(arch: str) -> ReceiptIdentity:
    return ReceiptIdentity(
        arch=arch,
        key_generation=10,
        release=1357,
        build=hashlib.sha256(b"Max synthetic build").digest(),
        cdhash=hashlib.sha256(f"Max test CD {arch}".encode()).digest()[:20],
        runtime=hashlib.sha256(f"Max test runtime {arch}".encode()).digest(),
    )


def vectors() -> dict[str, tuple[bytes, bytes]]:
    result: dict[str, tuple[bytes, bytes]] = {}
    for row in VECTORS.read_text(encoding="ascii").splitlines():
        arch, payload, signature = row.split()
        if arch in result:
            raise ValueError(f"duplicate vector for {arch}")
        result[arch] = bytes.fromhex(payload), bytes.fromhex(signature)
    return result


class ReceiptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.body, self.signature = vectors()["arm64"]
        self.expected = identity("arm64")

    def test_exact_native_vectors(self) -> None:
        signed = vectors()
        self.assertEqual(set(signed), {"arm64", "x86_64"})
        for arch, (body, signature) in signed.items():
            with self.subTest(arch=arch):
                expected = identity(arch)
                self.assertEqual(len(body), 116)
                self.assertEqual(expected.encode(), body)
                verify_fixture(body, signature, expected=expected, trusted_point=TEST_PIN)

    def rejected(self, body: bytes, signature: bytes, expected: ReceiptIdentity) -> None:
        with self.assertRaises(ReceiptRejected):
            verify_fixture(body, signature, expected=expected, trusted_point=TEST_PIN)

    def test_bad_framing_and_legacy_receipt(self) -> None:
        for end in range(len(self.body)):
            self.rejected(self.body[:end], self.signature, self.expected)
        self.rejected(self.body + b"\x00", self.signature, self.expected)
        self.rejected(self.expected.build.hex().encode(), b"", self.expected)
        for end in range(len(self.signature)):
            self.rejected(self.body, self.signature[:end], self.expected)
        self.rejected(self.body, self.signature + b"\x00", self.expected)

    def test_wrong_signer_and_bad_point(self) -> None:
        other = ec.generate_private_key(ec.SECP256R1())
        signed = other.sign(self.body, ec.ECDSA(hashes.SHA256()))
        self.rejected(self.body, signed, self.expected)
        for pin in (b"", bytes(65), TEST_PIN[1:], b"\x04" + bytes(64)):
            with self.assertRaises(ReceiptRejected):
                verify_fixture(self.body, self.signature, expected=self.expected, trusted_point=pin)

    def test_wrong_signature_with_correct_body(self) -> None:
        _, other = vectors()["x86_64"]
        self.rejected(self.body, other, self.expected)

    def test_signed_receipt_for_other_target_is_not_a_match(self) -> None:
        target = self.expected
        for other in (
            replace(target, arch="x86_64"),
            replace(target, key_generation=11),
            replace(target, release=1358),
            replace(target, build=b"B" * 32),
            replace(target, cdhash=b"C" * 20),
            replace(target, runtime=b"R" * 32),
        ):
            self.rejected(self.body, self.signature, other)
            self.rejected(other.encode(), self.signature, other)

    def test_every_body_byte_is_bound(self) -> None:
        for offset in range(len(self.body)):
            bad = bytearray(self.body)
            bad[offset] ^= 1
            self.rejected(bytes(bad), self.signature, self.expected)

    def test_no_development_encoding_or_implicit_padding(self) -> None:
        target = self.expected
        for bad in (
            replace(target, arch="development"),
            replace(target, key_generation=0),
            replace(target, key_generation=1 << 32),
            replace(target, release=-1),
            replace(target, release=1 << 64),
            replace(target, build=bytes(32)),
            replace(target, cdhash=b"short"),
            replace(target, runtime=target.runtime + b"trailing"),
        ):
            with self.assertRaises(ReceiptRejected):
                bad.encode()
