"""The provider token Apple accepts: ES256 header, claims and the renewal window."""

import base64
import json
from typing import cast

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from maxd.notify.token import (
    MIN_REFRESH_SECONDS,
    TOKEN_LIFETIME_SECONDS,
    ProviderToken,
    TokenKeyError,
    jwt_claims,
    jwt_header,
    read_key,
    sign_token,
)

_TEAM = "TEAM123456"
_KEY_ID = "KEY1234567"


def _key_pair() -> tuple[str, ec.EllipticCurvePublicKey]:
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")
    return pem, key.public_key()


def _decode(part: str) -> dict[str, object]:
    padded = part + "=" * (-len(part) % 4)
    value: object = json.loads(base64.urlsafe_b64decode(padded))
    assert isinstance(value, dict)
    return cast("dict[str, object]", value)


def _signature(raw: str) -> bytes:
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def test_the_header_and_claims_are_what_apple_expects() -> None:
    assert jwt_header(_KEY_ID) == {"alg": "ES256", "kid": _KEY_ID}
    assert jwt_claims(_TEAM, 1765350000) == {"iss": _TEAM, "iat": 1765350000}


def test_a_signed_token_verifies_with_its_public_key() -> None:
    pem, public_key = _key_pair()
    token = sign_token(jwt_header(_KEY_ID), jwt_claims(_TEAM, 1765350000), pem)
    head, claims, signature = token.split(".")
    assert _decode(head) == {"alg": "ES256", "kid": _KEY_ID}
    assert _decode(claims) == {"iss": _TEAM, "iat": 1765350000}
    raw = _signature(signature)
    assert len(raw) == 64
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    public_key.verify(der, f"{head}.{claims}".encode("ascii"), ec.ECDSA(hashes.SHA256()))


def test_the_token_is_signed_once_and_renewed_after_fifty_minutes() -> None:
    pem, _ = _key_pair()
    now = [1000.0]
    token = ProviderToken(_KEY_ID, _TEAM, pem, lambda: now[0])
    first = token.token()
    now[0] += TOKEN_LIFETIME_SECONDS - 1
    assert token.token() == first
    now[0] += 2
    renewed = token.token()
    assert renewed != first
    assert _decode(renewed.split(".")[1])["iat"] == int(now[0])


def test_the_hex_value_the_keychain_prints_becomes_a_key() -> None:
    pem, _ = _key_pair()
    assert read_key(pem.encode("utf-8").hex()) == pem.strip()
    assert read_key(pem) == pem.strip()
    assert read_key("  not a key  ") == "not a key"


def test_a_rejected_token_is_signed_again_only_after_twenty_minutes() -> None:
    pem, _ = _key_pair()
    now = [1000.0]
    token = ProviderToken(_KEY_ID, _TEAM, pem, lambda: now[0])
    first = token.token()
    assert token.invalidate() == first
    now[0] += MIN_REFRESH_SECONDS
    renewed = token.token()
    now[0] += MIN_REFRESH_SECONDS
    assert token.invalidate() != renewed


def test_a_key_that_cannot_be_read_is_refused() -> None:
    with pytest.raises(TokenKeyError, match="readable"):
        sign_token(jwt_header(_KEY_ID), jwt_claims(_TEAM, 1), "not a key")


def test_a_non_es256_key_is_refused() -> None:
    from cryptography.hazmat.primitives.asymmetric import ed25519

    pem = (
        ed25519.Ed25519PrivateKey.generate()
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode("utf-8")
    )
    with pytest.raises(TokenKeyError, match="ES256"):
        sign_token(jwt_header(_KEY_ID), jwt_claims(_TEAM, 1), pem)
