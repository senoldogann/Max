"""The APNs provider token: ES256 header, claims, signature and its cache."""

import base64
import json
from collections.abc import Callable

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from maxd.json_types import JsonObject

#: Apple accepts a provider token for one hour; renew it well before that.
TOKEN_LIFETIME_SECONDS = 50 * 60
_SIGNATURE_BYTES = 32


class TokenKeyError(RuntimeError):
    """The .p8 key cannot be used; its text never enters this message."""


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def jwt_header(key_id: str) -> JsonObject:
    """The JOSE header Apple expects: ES256 with the key's id."""
    return {"alg": "ES256", "kid": key_id}


def jwt_claims(team_id: str, issued_at: int) -> JsonObject:
    """The claims Apple expects: the team id and the issue time."""
    return {"iss": team_id, "iat": issued_at}


def _encode(part: JsonObject) -> str:
    return _b64url(json.dumps(part, separators=(",", ":"), sort_keys=True).encode("utf-8"))


def sign_token(header: JsonObject, claims: JsonObject, key_pem: str) -> str:
    """Sign one JWT with the owner's ES256 .p8 key."""
    try:
        key = serialization.load_pem_private_key(key_pem.encode("utf-8"), password=None)
    except (ValueError, TypeError) as error:
        raise TokenKeyError("The APNs key is not a readable .p8 key.") from error
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise TokenKeyError("The APNs key is not an ES256 key.")
    signing_input = f"{_encode(header)}.{_encode(claims)}"
    der = key.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256()))
    first, second = decode_dss_signature(der)
    raw = first.to_bytes(_SIGNATURE_BYTES, "big") + second.to_bytes(_SIGNATURE_BYTES, "big")
    return f"{signing_input}.{_b64url(raw)}"


class ProviderToken:
    """One signed provider token, renewed every ``TOKEN_LIFETIME_SECONDS``."""

    def __init__(
        self,
        key_id: str,
        team_id: str,
        key_pem: str,
        now: Callable[[], float],
    ) -> None:
        self._key_id = key_id
        self._team_id = team_id
        self._key_pem = key_pem
        self._now = now
        self._token = ""
        self._signed_at = 0.0

    def token(self) -> str:
        """The current token, signing a fresh one when the cache is stale."""
        current = self._now()
        if self._token and current - self._signed_at < TOKEN_LIFETIME_SECONDS:
            return self._token
        header = jwt_header(self._key_id)
        claims = jwt_claims(self._team_id, int(current))
        self._token = sign_token(header, claims, self._key_pem)
        self._signed_at = current
        return self._token
