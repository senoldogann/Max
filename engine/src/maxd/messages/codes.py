"""One-time codes from recent incoming texts: pure extraction and site matching.

A message counts only when it says it carries a code (a keyword in English
or Turkish), and the code is the candidate nearest that keyword. A code is
returned only for an http(s) page, and only from a message that names that
page's registrable domain (eTLD+1 by the public suffix list, private
section included) as a whole token: ``mybank.com`` for
``login.mybank.com``, never ``mybank`` alone, a lookalike suffix, a shared
host's parent (``github.io``) or the sender (review 528 r1, H3). With no
such page there is no code at all (H4). Two senders with different codes
naming one domain are ambiguous, so neither is returned (L5): anyone can
text the owner a code. Only the code, the sender and the age leave this
module; the message text never does.
"""

import ipaddress
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache

from publicsuffixlist import PublicSuffixList

#: How far back a code is looked for.
DEFAULT_WINDOW_MINUTES = 10

_KEYWORD = re.compile(
    r"code|kod|otp|passcode|pass code|password|şifre|sifre|parola|pin\b|"
    r"verification|verify|doğrulama|dogrulama|one[- ]time|tek kullanımlık|güvenlik|"
    r"security|login|giriş|sign[- ]in|2fa|two[- ]factor",
    re.IGNORECASE,
)
# A Google-style prefix (G-123456), a split code (123 456, 123-456), or 4-8
# digits standing alone: no digit, letter, decimal point or currency next to it.
_CANDIDATE = re.compile(
    r"(?<![\w.,$€£₺/])(?:[A-Z]-)?(?:\d{3}[ -]\d{3}|\d{4,8})(?![\w$€£₺%]|[.,]\d)"
)
_CURRENCY_AFTER = re.compile(r"\s?(?:tl|try|usd|eur|gbp|lira|dollars?|euros?)\b", re.IGNORECASE)
#: A domain-like run of characters in a message, compared whole.
_DOMAIN_TOKEN = re.compile(r"[a-z0-9](?:[a-z0-9.\-]*[a-z0-9])?")


@dataclass(frozen=True, slots=True)
class IncomingText:
    """One received text a code may sit in: Messages today, Mail later."""

    source: str
    sender: str
    received_at: datetime
    text: str


@dataclass(frozen=True, slots=True)
class FoundCode:
    code: str
    source: str
    sender: str
    received_at: datetime


def extract_code(text: str) -> str | None:
    """The one-time code ``text`` carries, or ``None`` when it names no code."""
    keywords = [match.start() for match in _KEYWORD.finditer(text)]
    if not keywords:
        return None
    best: tuple[int, str] | None = None
    for match in _CANDIDATE.finditer(text):
        if _CURRENCY_AFTER.match(text, match.end()):
            continue
        distance = min(abs(match.start() - at) for at in keywords)
        if best is None or distance < best[0]:
            best = (distance, match.group())
    if best is None:
        return None
    raw = best[1]
    if prefixed := re.fullmatch(r"([A-Z])-(.+)", raw):
        return f"{prefixed.group(1)}-{re.sub(r'[ -]', '', prefixed.group(2))}"
    return re.sub(r"[ -]", "", raw)


@cache
def _suffixes() -> PublicSuffixList:
    return PublicSuffixList()


def registrable_domain(host: str | None) -> str | None:
    """``host``'s eTLD+1 (``login.mybank.co.uk`` is ``mybank.co.uk``), or ``None``.

    An IP address, a single label, a bare public suffix or a non-ASCII host
    has none. The private section counts as a suffix, so ``evil.github.io``
    is its own domain, never ``github.io``.
    """
    name = (host or "").strip(".").lower()
    if not name or not name.isascii():
        return None
    try:
        ipaddress.ip_address(name.strip("[]"))
    except ValueError:
        pass
    else:
        return None
    return _suffixes().privatesuffix(name)


def names_domain(text: str, domain: str) -> bool:
    """Whether ``text`` names ``domain`` as a whole token, or a subdomain of it."""
    return any(
        token == domain or token.endswith(f".{domain}")
        for token in _DOMAIN_TOKEN.findall(text.casefold())
    )


def matching_codes(
    texts: Sequence[IncomingText], now: datetime, minutes: int, domain: str
) -> tuple[FoundCode, ...]:
    """Codes within ``minutes`` of ``now`` from texts naming ``domain``, newest first."""
    since = now - timedelta(minutes=minutes)
    found: list[FoundCode] = []
    for item in sorted(texts, key=lambda text: text.received_at, reverse=True):
        if item.received_at < since or item.received_at > now + timedelta(minutes=1):
            continue
        code = extract_code(item.text)
        if code is not None and names_domain(item.text, domain):
            found.append(FoundCode(code, item.source, item.sender, item.received_at))
    return tuple(found)


def _ambiguous(found: Sequence[FoundCode]) -> bool:
    """Different codes from different senders: one may be someone else's."""
    return len({item.sender for item in found}) > 1 and len({item.code for item in found}) > 1


def _age(found: FoundCode, now: datetime) -> str:
    minutes = max(0, int((now - found.received_at).total_seconds() // 60))
    return "under a minute ago" if minutes == 0 else f"{minutes} min ago"


_SENDER_SAFE = re.compile(r"[^\w@.+\- ]")


def describe_codes(found: Sequence[FoundCode], now: datetime, domain: str, minutes: int) -> str:
    """The tool's answer: the code and where it came from, never the message."""
    if not found:
        return (
            f"No one-time code naming {domain} arrived in Messages in the last {minutes} "
            "minutes. Wait for it and try again, or ask the owner for it."
        )
    if _ambiguous(found):
        return (
            f"Different senders texted different codes naming {domain}; ask the owner which "
            "one to use."
        )
    newest = found[0]
    sender = _SENDER_SAFE.sub("", newest.sender)[:80] or "unknown sender"
    return f"Code {newest.code} for {domain} from {sender} in {newest.source}, {_age(newest, now)}."
