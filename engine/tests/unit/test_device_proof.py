"""Device proof primitives: strict keys, canonical bytes, signatures.

The canonical-bytes case pins the exact wire form from
``docs/device-proof.md`` section 3, so the engine and the app agree byte
for byte. muse2 (task 163) sends a fixed cross-side vector later; it
belongs here as an extra case, not a replacement.
"""

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from maxd.store.device_proof import (
    canonical_policy_bytes,
    canonical_proof_bytes,
    decode_base64url,
    decode_proof_public_key,
    encode_base64url,
    new_nonce,
    verify_proof_signature,
)


def _key_pair() -> tuple[ec.EllipticCurvePrivateKey, bytes]:
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return private, der


def _sign(private: ec.EllipticCurvePrivateKey, data: bytes) -> str:
    return encode_base64url(private.sign(data, ec.ECDSA(hashes.SHA256())))


def test_canonical_policy_bytes_match_the_design_document() -> None:
    assert canonical_policy_bytes(7, "payment", "ask", "allow", 2, "n0nce") == (
        b"device-proof/v1\n7\npolicy:payment\nask\nallow\n2\npolicy\nn0nce\n"
    )


def test_canonical_policy_bytes_match_the_maxkit_vector() -> None:
    """The fixed vector muse2 (task 163) unit-tests byte for byte."""
    nonce = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
    assert decode_base64url(nonce) == bytes(range(32))
    canonical = canonical_policy_bytes(7, "payment", "ask", "allow", 3, nonce)
    assert len(canonical) == 96
    assert canonical == (
        b"device-proof/v1\n7\npolicy:payment\nask\nallow\n3\npolicy\n"
        b"AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8\n"
    )


def test_canonical_mode_bytes_match_the_agreed_vectors() -> None:
    """The fixed vectors muse (task 166) signs byte for byte."""
    nonce = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
    assert canonical_proof_bytes(
        7, "conversation:42", "ask_risky", "full_auto", "none", "conversation_mode", nonce
    ) == (
        b"device-proof/v1\n7\nconversation:42\nask_risky\nfull_auto\nnone\nconversation_mode\n"
        b"AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8\n"
    )
    assert canonical_proof_bytes(
        7, "schedule:9", "ask_risky", "full_auto", "none", "schedule_mode", nonce
    ) == (
        b"device-proof/v1\n7\nschedule:9\nask_risky\nfull_auto\nnone\nschedule_mode\n"
        b"AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8\n"
    )


def test_a_generated_key_signs_and_verifies() -> None:
    private, der = _key_pair()
    canonical = canonical_policy_bytes(7, "payment", "ask", "allow", 2, "n0nce")
    assert verify_proof_signature(der, _sign(private, canonical), canonical)


def test_verification_rejects_a_different_diff_or_device() -> None:
    private, der = _key_pair()
    canonical = canonical_policy_bytes(7, "payment", "ask", "allow", 2, "n0nce")
    signature = _sign(private, canonical)
    assert not verify_proof_signature(
        der, signature, canonical_policy_bytes(7, "payment", "ask", "inherit", 2, "n0nce")
    )
    assert not verify_proof_signature(
        der, signature, canonical_policy_bytes(8, "payment", "ask", "allow", 2, "n0nce")
    )
    assert not verify_proof_signature(der, "not-base64!!!", canonical)
    other, _ = _key_pair()
    assert not verify_proof_signature(der, _sign(other, canonical), canonical)


def test_key_decoding_is_strict() -> None:
    _, der = _key_pair()
    assert decode_proof_public_key(encode_base64url(der)) == der
    padded = encode_base64url(der) + "="
    for bad in (padded, "not a key!!!", encode_base64url(b"hello"), ""):
        with pytest.raises(ValueError):
            decode_proof_public_key(bad)
    p384 = ec.generate_private_key(ec.SECP384R1())
    der384 = p384.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    with pytest.raises(ValueError):
        decode_proof_public_key(encode_base64url(der384))


def test_base64url_rejects_padding_and_foreign_alphabets() -> None:
    assert decode_base64url(encode_base64url(b"abc")) == b"abc"
    for bad in ("YQ==", "ab+c", "ab/c", "a"):
        with pytest.raises(ValueError):
            decode_base64url(bad)


def test_a_nonce_is_32_random_bytes_without_padding() -> None:
    nonce = new_nonce()
    assert len(nonce) == 43
    assert "=" not in nonce
    assert len(decode_base64url(nonce)) == 32
    assert new_nonce() != nonce
