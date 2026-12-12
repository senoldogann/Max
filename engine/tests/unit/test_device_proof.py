"""Device proof primitives: strict keys, canonical bytes, signatures.

The canonical-bytes case pins the exact wire form from
``docs/device-proof.md`` section 3, so the engine and the app agree byte
for byte. muse2 (task 163) sends a fixed cross-side vector later; it
belongs here as an extra case, not a replacement.
"""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from maxd.schedules.models import (
    ScheduleSpec,
    schedule_create_canonical_spec,
    schedule_create_proof_target,
    schedule_edit_canonical_spec,
    schedule_edit_proof_target,
)
from maxd.store import DeviceTokenStore, connect
from maxd.store.device_proof import (
    DeviceProof,
    DeviceProofError,
    canonical_policy_bytes,
    canonical_proof_bytes,
    decode_base64url,
    decode_proof_public_key,
    encode_base64url,
    new_nonce,
    verify_and_consume_proof,
    verify_proof_signature,
)
from maxd.store.policy import PolicyStore
from maxd.store.tokens import PAIR_APPROVAL_SECONDS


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


def test_schedule_create_canonical_spec_matches_the_shared_vector() -> None:
    """The vector MaxKit pins in DeviceProofFlowTests (task 215).

    Sorted-key JSON of prompt, cron, timezone and approval_mode; the
    target is its sha256. Trimming and cron whitespace collapse are
    part of the form, and a one-off's cron is null.
    """
    canonical = schedule_create_canonical_spec(
        '  Plan "x" ä  ', "0  9 * * 1-5", "Europe/Helsinki", "full_auto"
    )
    assert canonical == (
        '{"approval_mode":"full_auto","cron":"0 9 * * 1-5",'
        '"prompt":"Plan \\"x\\" ä","timezone":"Europe/Helsinki"}'
    )
    assert (
        schedule_create_proof_target('Plan "x" ä', "0 9 * * 1-5", "Europe/Helsinki", "full_auto")
        == "schedule:new:3184f0e95a50a1aece9fa8a3f7ab7324581eeae39e65ae973ff59464fe015c80"
    )
    assert schedule_create_canonical_spec("Plan", None, "Europe/Helsinki", "full_auto") == (
        '{"approval_mode":"full_auto","cron":null,"prompt":"Plan","timezone":"Europe/Helsinki"}'
    )


def test_schedule_edit_canonical_spec_matches_the_shared_vector() -> None:
    """The vector MaxKit pins in DeviceProofFlowTests (task 278).

    Like the create spec, plus kind and run_at (whole epoch seconds,
    null for cron), so an edit signature binds when it runs too.
    """
    assert schedule_edit_canonical_spec(
        '  Plan "x" ä  ', "cron", "0  9 * * 1-5", None, "Europe/Helsinki", "full_auto"
    ) == (
        '{"approval_mode":"full_auto","cron":"0 9 * * 1-5","kind":"cron",'
        '"prompt":"Plan \\"x\\" ä","run_at":null,"timezone":"Europe/Helsinki"}'
    )
    spec = ScheduleSpec(
        prompt='Plan "x" ä',
        kind="cron",
        cron="0 9 * * 1-5",
        timezone="Europe/Helsinki",
        approval_mode="full_auto",
    )
    assert schedule_edit_proof_target("9", spec) == (
        "schedule:9:6e279949f89cfdbfc423499778fc2c32484748dec93377a88e890a7f2181361b"
    )
    run_at = datetime(2027, 1, 1, 9, 0, tzinfo=UTC)
    assert schedule_edit_canonical_spec(
        "Plan", "once", None, run_at, "Europe/Helsinki", "full_auto"
    ) == (
        '{"approval_mode":"full_auto","cron":null,"kind":"once","prompt":"Plan",'
        '"run_at":1798794000,"timezone":"Europe/Helsinki"}'
    )


def test_schedule_create_canonical_spec_escapes_like_maxkit() -> None:
    """The second vector MaxKit pins (task 215).

    Unicode White_Space is trimmed (what ``strip_whitespace`` trims), but
    U+001F is not, unlike ``str.strip()``; controls escape as lowercase
    ``\\u00xx``; slash, non-ASCII and astral scalars stay raw UTF-8.
    """
    prompt = '\u3000\x1fTab\tq"\\/é😀\x01\n'
    assert schedule_create_canonical_spec(prompt, None, "Europe/Istanbul", "full_auto") == (
        '{"approval_mode":"full_auto","cron":null,'
        '"prompt":"\\u001fTab\\tq\\"\\\\/é😀\\u0001","timezone":"Europe/Istanbul"}'
    )
    assert (
        schedule_create_proof_target(prompt, None, "Europe/Istanbul", "full_auto")
        == "schedule:new:684fbd7ad0ad1f0cdb71aef06b92a4c0aae92cbc30264a1bf98b7cd3e815472f"
    )
    # The cron collapses like ``str.split()``, U+001F included; MaxKit
    # pins the same line.
    assert schedule_create_canonical_spec(
        "Plan", "\x1f0\xa0 9\t*\n* *\u3000", "Etc/UTC", "full_auto"
    ) == ('{"approval_mode":"full_auto","cron":"0 9 * * *","prompt":"Plan","timezone":"Etc/UTC"}')


def test_canonical_prompt_is_the_stored_prompt() -> None:
    """A prompt the store keeps with U+001F signs with U+001F (task 215).

    ``strip_whitespace`` keeps U+001C..U+001F, so the canonical spec must
    too, or one signature would match two different stored prompts.
    """
    spec = ScheduleSpec.model_validate(
        {"prompt": "\u00a0\x1fPlan\x1f\u2028", "kind": "cron", "cron": "0  9 * * *"}
    )
    assert spec.prompt == "\x1fPlan\x1f"
    assert spec.cron == "0 9 * * *"
    canonical = schedule_create_canonical_spec(spec.prompt, spec.cron, "Etc/UTC", "full_auto")
    assert '"prompt":"\\u001fPlan\\u001f"' in canonical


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


def test_verification_rejects_a_non_p256_curve() -> None:
    """A valid P-384 signature over the same bytes still fails: P-256 only."""
    p384 = ec.generate_private_key(ec.SECP384R1())
    der384 = p384.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    canonical = canonical_policy_bytes(7, "payment", "ask", "allow", 2, "n0nce")
    signature = encode_base64url(p384.sign(canonical, ec.ECDSA(hashes.SHA256())))
    assert not verify_proof_signature(der384, signature, canonical)


def _active_device(
    tmp_path: Path,
) -> tuple[Path, DeviceTokenStore, int, ec.EllipticCurvePrivateKey, str]:
    """An active paired device with a P-256 key enrolled, on a fresh store."""
    path = tmp_path / "maxd.sqlite3"
    tokens = DeviceTokenStore(path)
    tokens.initialize()
    device = tokens.lookup(tokens.create_device_token("Phone"))
    assert device is not None
    private, der = _key_pair()
    key_text = encode_base64url(der)
    assert tokens.set_proof_key(device.id, key_text)
    return path, tokens, device.id, private, key_text


def _signed_proof(
    path: Path, device_id: int, private: ec.EllipticCurvePrivateKey
) -> tuple[str, str]:
    """A fresh challenge for the device and a signature over its bytes."""
    challenge = PolicyStore(path).create_challenge(device_id, datetime.now(UTC))
    canonical = canonical_proof_bytes(
        device_id, "policy:payment", "ask", "allow", "2", "policy", challenge.nonce
    )
    signature = encode_base64url(private.sign(canonical, ec.ECDSA(hashes.SHA256())))
    return challenge.challenge_id, signature


def _verify(path: Path, device_id: int, challenge_id: str, signature: str) -> None:
    with closing(connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        verify_and_consume_proof(
            connection,
            DeviceProof(device_id, challenge_id, signature),
            "policy:payment",
            "ask",
            "allow",
            "2",
            "policy",
        )


def test_active_device_proof_verifies_and_consumes(tmp_path: Path) -> None:
    path, _, device_id, private, _ = _active_device(tmp_path)
    challenge_id, signature = _signed_proof(path, device_id, private)
    before = datetime.now(UTC)
    _verify(path, device_id, challenge_id, signature)
    after = datetime.now(UTC)
    with sqlite3.connect(path) as connection:
        consumed = connection.execute(
            "SELECT consumed_at FROM policy_challenges WHERE challenge_id = ?",
            (challenge_id,),
        ).fetchone()
    assert consumed is not None and consumed[0] is not None
    assert before.timestamp() <= consumed[0] <= after.timestamp()


def test_pending_device_cannot_use_its_key(tmp_path: Path) -> None:
    """The key sits on the pending row until allow; it cannot sign yet."""
    path = tmp_path / "maxd.sqlite3"
    tokens = DeviceTokenStore(path)
    tokens.initialize()
    private, der = _key_pair()
    device_id, _ = tokens.create_pending(
        "Phone", None, datetime.now(UTC), PAIR_APPROVAL_SECONDS, encode_base64url(der)
    )
    challenge_id, signature = _signed_proof(path, device_id, private)
    with pytest.raises(DeviceProofError):
        _verify(path, device_id, challenge_id, signature)


def test_revoked_device_cannot_use_its_key(tmp_path: Path) -> None:
    """A revoked row keeps no usable key, even if the key column survived."""
    path, _, device_id, private, _ = _active_device(tmp_path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute(
            "UPDATE devices SET revoked_at = ? WHERE id = ?",
            (datetime.now(UTC).isoformat(), device_id),
        )
    challenge_id, signature = _signed_proof(path, device_id, private)
    with pytest.raises(DeviceProofError):
        _verify(path, device_id, challenge_id, signature)


def test_stored_non_p256_key_is_unreadable(tmp_path: Path) -> None:
    """A P-384 key stored past enrollment is refused before the signature."""
    path, tokens, device_id, _, _ = _active_device(tmp_path)
    p384 = ec.generate_private_key(ec.SECP384R1())
    der384 = p384.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    assert tokens.set_proof_key(device_id, encode_base64url(der384))
    challenge_id, signature = _signed_proof(path, device_id, p384)
    with pytest.raises(DeviceProofError):
        _verify(path, device_id, challenge_id, signature)
