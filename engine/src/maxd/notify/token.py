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
#: Apple rejects a token refreshed more often than this, so a forced refresh waits.
MIN_REFRESH_SECONDS = 20 * 60
_SIGNATURE_BYTES = 32
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


class TokenKeyError(RuntimeError):
    """The .p8 key cannot be used; its text never enters this message."""


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def read_key(text: str) -> str:
    """Return the .p8 key text, decoding the hex that ``security -w`` prints.

    The Keychain tool prints a value hex-encoded when the stored item holds
    newlines, which every multi-line PEM does. Text that is not hex, or that
    decodes to something other than a key, comes back as it was.
    """
    stripped = text.strip()
    if not stripped or len(stripped) % 2 or any(char not in _HEX_DIGITS for char in stripped):
        return stripped
    try:
        decoded = bytes.fromhex(stripped).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return stripped
    return decoded.strip() if "BEGIN" in decoded else stripped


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
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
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

    def invalidate(self) -> str:
        """Drop the cached token after Apple rejected it, then sign again.

        Apple rejects a token refreshed more often than every 20 minutes, so
        a younger token stays and the next call returns it unchanged.
        """
        if self._token and self._now() - self._signed_at >= MIN_REFRESH_SECONDS:
            self._token = ""
        return self.token()
