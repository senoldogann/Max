"""One-time codes from recent incoming texts: pure extraction and site matching.

A message counts only when it says it carries a code (a keyword in English
or Turkish), and the code is the candidate nearest that keyword. When the
run is on a page, only a message that names that page's site is returned:
a code meant for the owner's bank must never be typed into a page some
other site serves (the page may have been reached through an injected
instruction). Only the code, the sender and the age leave this module;
the message text never does.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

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
#: Labels that are a suffix, never the site's own name.
_SUFFIX_LABELS = frozenset(
    {"com", "net", "org", "co", "io", "app", "dev", "gov", "edu", "uk", "tr", "de", "www"}
)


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
    site_named: bool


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


def site_names(host: str) -> tuple[str, ...]:
    """The words a message would use for ``host``: its name labels, longest first.

    ``accounts.google.com`` names ``google``; ``www.my-bank.co.uk`` names
    ``my-bank`` and ``my bank``. Generic subdomains and suffixes are dropped.
    """
    labels = [label for label in host.lower().strip(".").split(".") if label]
    if len(labels) < 2:
        return tuple(labels)
    core = labels[:-1]
    while len(core) > 1 and core[-1] in _SUFFIX_LABELS:
        core.pop()
    name = core[-1]
    names = {name, name.replace("-", " "), name.replace("-", "")}
    return tuple(sorted((n for n in names if len(n) >= 2), key=len, reverse=True))


def names_site(text: str, sender: str, host: str) -> bool:
    """Whether the message or its sender names the site ``host`` serves."""
    haystack = f"{text}\n{sender}".casefold()
    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", haystack)
        for name in site_names(host)
    )


def newest_code(
    texts: Sequence[IncomingText], now: datetime, minutes: int, host: str | None
) -> FoundCode | None:
    """The newest code within ``minutes`` of ``now``; matched to ``host`` when given."""
    since = now - timedelta(minutes=minutes)
    for item in sorted(texts, key=lambda text: text.received_at, reverse=True):
        if item.received_at < since or item.received_at > now + timedelta(minutes=1):
            continue
        code = extract_code(item.text)
        if code is None:
            continue
        named = host is not None and names_site(item.text, item.sender, host)
        if host is not None and not named:
            continue
        return FoundCode(code, item.source, item.sender, item.received_at, named)
    return None


def _age(found: FoundCode, now: datetime) -> str:
    minutes = max(0, int((now - found.received_at).total_seconds() // 60))
    return "under a minute ago" if minutes == 0 else f"{minutes} min ago"


_SENDER_SAFE = re.compile(r"[^\w@.+\- ]")


def describe_code(found: FoundCode | None, now: datetime, host: str | None, minutes: int) -> str:
    """The tool's answer: the code and where it came from, never the message."""
    if found is None:
        where = f" naming {host}" if host else ""
        return (
            f"No one-time code{where} arrived in Messages in the last {minutes} minutes. "
            "Wait for it and try again, or ask the owner for it."
        )
    sender = _SENDER_SAFE.sub("", found.sender)[:80] or "unknown sender"
    matched = f"; it names {host}" if found.site_named and host else ""
    return f"Code {found.code} from {sender} in {found.source}, {_age(found, now)}{matched}."
