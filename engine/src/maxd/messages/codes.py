"""One-time codes from recent incoming texts: pure extraction and site matching.

A message counts only when it says it carries a code (a keyword in English
or Turkish), and the code is the candidate nearest that keyword. A code is
returned only for an http(s) page, and only from a message that names that
page's host as a whole token: the page host itself, or a subdomain of a
host the message names (``@mybank.com`` serves ``login.mybank.com``), never
``mybank`` alone, a lookalike suffix, a shared host's parent
(``github.io``) or the sender (review 528 r1, H3), a user-content host
under the same registrable domain (``@accounts.google.com`` serves
``accounts.google.com``, never ``sites.google.com``; review 528 r2, N3),
or the ASCII tail of an IDN name (``şirket.com.tr`` never names
``irket.com.tr``; N1). With no such page there is no code at all (H4).
Two senders with different codes naming one domain are ambiguous, so
neither is returned (L5): anyone can text the owner a code. Only the
code, the sender and the age leave this module; the message text never
does.
"""

import ipaddress
import re
import unicodedata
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


#: Characters that join a word without being letters: a hyphen, an
#: underscore and the zero-width joiners sit inside IDN labels, so the
#: ASCII tail after one is still a tail (``ş-mybank.com`` names no
#: ``mybank.com``; review 528 r2, N1). The IDNA CONTEXTO punctuation
#: (Catalan ``l·l``, the Greek keraia, the Hebrew geresh and gershayim,
#: the katakana middle dot) and the two characters a browser maps onto
#: them (U+0387, U+FF65) sit inside a label too: ``col·legi.cat`` names
#: no ``legi.cat`` (review 528 r3, finding 2).
_JOINERS = "-_\u00b7\u0375\u05f3\u05f4\u30fb\u0387\uff65"
#: Dashes that end a sentence clause, never sit inside a label (IDNA2008
#: disallows every dash but ``-``, and a browser maps none of these onto
#: ``-``): ``mybank.com—do not share`` still names ``mybank.com``
#: (review 528 r3, finding 3). The hyphen lookalikes U+2010, U+2011,
#: U+FE63 and U+FF0D stay joiners.
_SENTENCE_DASHES = "\u2013\u2014\u2015\u2e3a\u2e3b\ufe31\ufe32\ufe58"
#: Label separators, ASCII and the IDNA-mapped full stops: a token next
#: to one with a letter beyond it is one label of a longer name
#: (``mybank.com.рф`` names no ``mybank.com``), while a sentence-final
#: full stop frees it (``mybank.com.`` still names ``mybank.com``).
_SEPARATORS = ".\u3002\uff0e\uff61"


def _is_joiner(char: str) -> bool:
    # Pd covers the hyphen lookalikes (fullwidth U+FF0D included) that
    # sit inside a label the way "-" does.
    if char in _JOINERS:
        return True
    return char not in _SENTENCE_DASHES and unicodedata.category(char) in ("Cf", "Pc", "Pd")


def _ascii_lower(text: str) -> str:
    """``text`` with only its ASCII letters lowercased.

    ``casefold`` turns ``ß`` into ``ss``, so ``straße.de`` would name
    ``strasse.de``, while a browser resolves ``straße.de`` to the different
    domain ``xn--strae-oqa.de`` (review 528 r3, finding 1). A non-ASCII
    letter left as it is stays a word boundary, and the tail check drops
    the ASCII fragments around it.
    """
    return "".join(char.lower() if char.isascii() else char for char in text)


def _continues_word(text: str, index: int, step: int) -> bool:
    """Whether the word continues past ``index`` in direction ``step``.

    A letter or a digit does it, ASCII or not, and so does a combining mark:
    a decomposed ``ü`` is a letter plus U+0308, and the mark sits between
    that letter and the ASCII tail. Joiners are looked through, so a
    hyphen, underscore or zero-width joiner between a non-ASCII letter
    and the tail does not free the tail either (review 528 r2, N1).
    A label separator with a letter beyond it continues the name too:
    ``mybank.com.рф`` is a different registrable domain, not
    ``mybank.com`` plus punctuation.
    """
    while 0 <= index < len(text) and _is_joiner(text[index]):
        index += step
    if not 0 <= index < len(text):
        return False
    char = text[index]
    if char in _SEPARATORS:
        beyond = index + step
        while 0 <= beyond < len(text) and _is_joiner(text[beyond]):
            beyond += step
        if not 0 <= beyond < len(text):
            return False
        char = text[beyond]
    return char.isalnum() or unicodedata.category(char)[0] == "M"


def _domain_tokens(text: str) -> list[str]:
    """Domain-like tokens in ``text``, each bounded by a non-letter, non-digit.

    ``_DOMAIN_TOKEN`` stops at a non-ASCII letter, so a text naming an IDN
    domain (``şirket.com.tr``) also carries the ASCII tail after the last
    non-ASCII letter (``irket.com.tr``). A token that starts or ends next
    to a letter or digit — ASCII or not, a combining mark included — is
    that tail, not a domain the text names, so it is dropped
    (review 528 r2, N1).
    """
    tokens: list[str] = []
    for match in _DOMAIN_TOKEN.finditer(text):
        if match.start() and _continues_word(text, match.start() - 1, -1):
            continue
        if match.end() < len(text) and _continues_word(text, match.end(), 1):
            continue
        tokens.append(match.group())
    return tokens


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
        for token in _domain_tokens(_ascii_lower(text))
    )


def names_page_host(text: str, host: str) -> bool:
    """Whether ``text`` names ``host`` or a domain ``host`` sits under.

    A WebOTP-style code binds to the page's exact host, so a text naming
    ``accounts.google.com`` must not hand its code to a user-content page
    on ``sites.google.com`` even though both share the registrable domain
    (review 528 r2, N3). ``host`` matches a token the text names only when
    it equals the token or is a subdomain of it, and the token stays inside
    ``host``'s registrable domain (the floor that keeps a bare suffix like
    ``com`` from matching every ``*.com`` page).
    """
    host = _ascii_lower(host.strip("."))
    domain = registrable_domain(host)
    if domain is None:
        return False
    for token in _domain_tokens(_ascii_lower(text)):
        if (token == host or host.endswith(f".{token}")) and registrable_domain(token) == domain:
            return True
    return False


def matching_codes(
    texts: Sequence[IncomingText], now: datetime, minutes: int, host: str
) -> tuple[FoundCode, ...]:
    """Codes within ``minutes`` of ``now`` from texts naming ``host``, newest first."""
    since = now - timedelta(minutes=minutes)
    found: list[FoundCode] = []
    for item in sorted(texts, key=lambda text: text.received_at, reverse=True):
        if item.received_at < since or item.received_at > now + timedelta(minutes=1):
            continue
        code = extract_code(item.text)
        if code is not None and names_page_host(item.text, host):
            found.append(FoundCode(code, item.source, item.sender, item.received_at))
    return tuple(found)


def _ambiguous(found: Sequence[FoundCode]) -> bool:
    """Different codes from different senders: one may be someone else's."""
    return len({item.sender for item in found}) > 1 and len({item.code for item in found}) > 1


def _age(found: FoundCode, now: datetime) -> str:
    minutes = max(0, int((now - found.received_at).total_seconds() // 60))
    return "under a minute ago" if minutes == 0 else f"{minutes} min ago"


_SENDER_SAFE = re.compile(r"[^\w@.+\- ]")


def describe_codes(found: Sequence[FoundCode], now: datetime, host: str, minutes: int) -> str:
    """The tool's answer: the code and where it came from, never the message."""
    if not found:
        return (
            f"No one-time code naming {host} arrived in Messages in the last {minutes} "
            "minutes. Wait for it and try again, or ask the owner for it."
        )
    if _ambiguous(found):
        return (
            f"Different senders texted different codes naming {host}; ask the owner which "
            "one to use."
        )
    newest = found[0]
    sender = _SENDER_SAFE.sub("", newest.sender)[:80] or "unknown sender"
    return f"Code {newest.code} for {host} from {sender} in {newest.source}, {_age(newest, now)}."
