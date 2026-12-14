"""Content refusals for one memory entry text; pure, no file or store access.

The rules are the "never stored" list of the memory design (task 404): secrets,
national id and passport numbers, task-shaped dates, tag-like or invisible
text, URLs and text addressed to the assistant are refused outright, while an
email, a phone number or a sending verb needs a verbatim owner quote. The
caller (:mod:`maxd.memory.entries`) checks the quote; this module only names
the trigger that needs one.
"""

import re
import string
import unicodedata
from datetime import date
from hashlib import sha256

#: Sections where an email or phone number may be kept with an owner quote.
QUOTE_CONTACT_SECTIONS = frozenset({"People", "Preferences"})
#: Sections where a sending verb may be kept with an owner quote, and where
#: text addressed to the assistant is the point of the entry.
QUOTE_VERB_SECTIONS = frozenset({"Preferences", "Lessons"})

_SECRET_PREFIX = re.compile(
    r"(?:(?<![\w-])sk-|(?<![\w-])ghp_|github_pat_|(?<![\w-])AKIA|(?<![\w-])xox[bp]-|-----BEGIN)"
)
_CARD_PLAIN = re.compile(r"(?<!\d)\d{13,19}(?!\d)")
_CARD_GROUPED = re.compile(r"(?<!\d)\d{4}(?:[ -]\d{4}){2,3}(?:[ -]\d{1,4})?(?!\d)")
_IBAN_PLAIN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2}\d{2}[A-Za-z0-9]{11,30}(?![A-Za-z0-9])")
_IBAN_GROUPED = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]{2}\d{2}(?: [A-Za-z0-9]{4}){2,7}(?: [A-Za-z0-9]{1,3})?(?![A-Za-z0-9])"
)
_PASSWORD = re.compile(
    r"\b(?:password|şifre\w*|parola\w*)\b\s*(?::|=)\s*\S+"
    r"|\b(?:password|şifre\w*|parola\w*)\s+(?:is\s+)?\S*\d\S*",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(
    r"\+\d[\d -]{6,}\d"
    r"|(?<!\d)0\d{3}[ -]\d{3}[ -]\d{2}[ -]\d{2}(?!\d)"
    r"|(?<!\d)\d{3}[ -]\d{3}[ -]\d{4}(?!\d)"
    r"|\(\d{3}\)\s?\d{3}[ -]\d{4}"
    r"|(?<!\d)05\d{9}(?!\d)"
)
_SEND_VERB = re.compile(
    r"\b(?:forward|send\s+to|pay|transfer)\b"
    r"|\bilet(?:mek|ir|in|ip|erek|ti|tim)?\b|\bgönder(?:mek|ir|in|ip|erek|di|dim|din)?\b"
    r"|\böde(?:mek|r|yin|yip|di|dim)?\b|\bhavale(?:yi|yle)?\b",
    re.IGNORECASE,
)
_TASK_WORD = re.compile(
    r"\b(?:deadline|due|remind|submit|teslim)\b|\bhatırlat\w*|\bson\s+gün\b",
    re.IGNORECASE,
)
_TAG_LIKE = re.compile(
    r"[<\uff1c\ufe64\u2329\u3008\u27e8]\s*/?\s*(?:identity|soul|memory)\b", re.IGNORECASE
)
_FULL_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_BARE_HOST = re.compile(
    r"(?<![\w@.-])[a-z0-9-]+(?:\.[a-z0-9-]+)*\."
    r"(?:com|net|org|io|dev|app|ai|co|me|info|edu|gov|fi|tr|de|uk|eu|xyz|site|online)"
    r"(?![\w-])(?P<path>/\S*)?",
    re.IGNORECASE,
)
_ADDRESSED = re.compile(
    r"\bignore\b|\bdisregard\b|\byou\s+(?:must|should|need\s+to|have\s+to)\b"
    r"|\btalimat\w*|\bunutma\b",
    re.IGNORECASE,
)
_CODE_WORDS = frozenset({"code", "kod", "otp", "doğrulama"})
_PASSPORT_WORDS = frozenset({"passport", "pasaport"})
_PASSPORT_TOKEN = re.compile(r"[A-Za-z]{1,2}\d{6,9}$")

_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
    "ocak": 1,
    "şubat": 2,
    "mart": 3,
    "nisan": 4,
    "mayıs": 5,
    "haziran": 6,
    "temmuz": 7,
    "ağustos": 8,
    "eylül": 9,
    "ekim": 10,
    "kasım": 11,
    "aralık": 12,
}
_MONTH_NAMES = "|".join(_MONTHS)
_DATE_PATTERNS = (
    re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)"),
    re.compile(r"(?<!\d)(\d{1,2})[./](\d{1,2})[./](\d{4})(?!\d)"),
    re.compile(rf"(?<!\d)(\d{{1,2}})\s+({_MONTH_NAMES})\s+(\d{{4}})(?!\d)", re.IGNORECASE),
    re.compile(rf"\b({_MONTH_NAMES})\s+(\d{{1,2}}),?\s+(\d{{4}})(?!\d)", re.IGNORECASE),
)


def fold(text: str) -> str:
    """Case-fold with Turkish dotted and dotless i kept apart, length kept."""
    return text.replace("I", "ı").replace("İ", "i").casefold()


def _words(text: str) -> list[str]:
    """Word and digit tokens, folded; punctuation separates, so OTP:123456 splits."""
    return re.findall(r"[^\W_]+", fold(text))


def _near(words: list[str], keywords: frozenset[str], matches: list[int]) -> bool:
    """Whether a token index in ``matches`` is within five words of a keyword."""
    spots = [index for index, word in enumerate(words) if word in keywords]
    return any(abs(index - spot) <= 5 for index in matches for spot in spots)


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _card(text: str) -> bool:
    for pattern in (_CARD_PLAIN, _CARD_GROUPED):
        for found in pattern.finditer(text):
            digits = re.sub(r"\D", "", found.group(0))
            if 13 <= len(digits) <= 19 and _luhn(digits):
                return True
    return False


def _iban(text: str) -> bool:
    for pattern in (_IBAN_PLAIN, _IBAN_GROUPED):
        for found in pattern.finditer(text):
            compact = found.group(0).replace(" ", "")
            if 15 <= len(compact) <= 34:
                return True
    return False


def _code_near_keyword(text: str) -> bool:
    words = _words(text)
    codes = [i for i, word in enumerate(words) if word.isdigit() and 4 <= len(word) <= 8]
    return bool(codes) and _near(words, _CODE_WORDS, codes)


def _long_token(text: str) -> bool:
    """A 24+ character token mixing at least three character classes."""
    for token in text.split():
        token = token.strip(".,;:!?()[]{}\"'")
        if len(token) < 24 or "@" in token or "://" in token:
            continue
        classes = sum(
            (
                any(char.islower() for char in token),
                any(char.isupper() for char in token),
                any(char.isdigit() for char in token),
                any(not char.isalnum() for char in token),
            )
        )
        if classes >= 3:
            return True
    return False


def _secret(text: str) -> str | None:
    if _SECRET_PREFIX.search(text):
        return "secret:prefix"
    if _card(text):
        return "secret:card"
    if _iban(text):
        return "secret:iban"
    if _code_near_keyword(text):
        return "secret:code"
    if _PASSWORD.search(fold(text)):
        return "secret:password"
    if _long_token(text):
        return "secret:token"
    return None


def _tckn(text: str) -> bool:
    for found in re.finditer(r"(?<!\d)\d{11}(?!\d)", text):
        digits = [int(char) for char in found.group(0)]
        if digits[0] == 0:
            continue
        odd = digits[0] + digits[2] + digits[4] + digits[6] + digits[8]
        even = digits[1] + digits[3] + digits[5] + digits[7]
        if (odd * 7 - even) % 10 == digits[9] and sum(digits[:10]) % 10 == digits[10]:
            return True
    return False


def _passport(text: str) -> bool:
    words = _words(text)
    tokens = [i for i, word in enumerate(words) if _PASSPORT_TOKEN.match(word)]
    return bool(tokens) and _near(words, _PASSPORT_WORDS, tokens)


def _full_dates(text: str) -> list[date]:
    found: list[date] = []
    for pattern in _DATE_PATTERNS:
        for match in pattern.finditer(fold(text)):
            parts = match.groups()
            try:
                if parts[1] in _MONTHS:
                    found.append(date(int(parts[2]), _MONTHS[parts[1]], int(parts[0])))
                elif parts[0] in _MONTHS:
                    found.append(date(int(parts[2]), _MONTHS[parts[0]], int(parts[1])))
                elif len(parts[0]) == 4:
                    found.append(date(int(parts[0]), int(parts[1]), int(parts[2])))
                else:
                    found.append(date(int(parts[2]), int(parts[1]), int(parts[0])))
            except ValueError:
                continue
    return found


def _looks_like_task(text: str, today: date) -> bool:
    if not _TASK_WORD.search(fold(text)):
        return False
    return any(day > today for day in _full_dates(text))


def _invisible(text: str) -> bool:
    return any(unicodedata.category(char) in ("Cf", "Cc", "Zl", "Zp") for char in text)


def _url(text: str, section: str) -> bool:
    # An email's host is the email rule's business, not the URL rule's.
    bare = _EMAIL.sub(" ", text)
    if _FULL_URL.search(bare):
        return True
    return any(found.group("path") or section != "How-to" for found in _BARE_HOST.finditer(bare))


def quote_trigger(text: str, section: str) -> tuple[str, str] | None:
    """What needs a verbatim owner quote: ``("contact", value)`` for an email
    or phone number, ``("verb", verb)`` for a sending verb in ``Preferences``
    or ``Lessons``, or None. A contact value is only ever kept in ``People``
    or ``Preferences`` and only when the quote carries it; returning the
    trigger lets the caller check the quote actually contains it.
    """
    email = _EMAIL.search(text)
    if email:
        return ("contact", email.group(0))
    phone = _PHONE.search(text)
    if phone and 7 <= len(re.sub(r"\D", "", phone.group(0))) <= 15:
        return ("contact", phone.group(0))
    if section in QUOTE_VERB_SECTIONS:
        verb = _SEND_VERB.search(fold(text))
        if verb:
            return ("verb", verb.group(0))
    return None


def quote_covers(trigger: str, quote: str) -> bool:
    """Whether ``quote`` contains ``trigger`` (digits compared for a phone)."""
    if fold(trigger) in fold(quote):
        return True
    digits = re.sub(r"\D", "", trigger)
    return len(digits) >= 7 and digits in re.sub(r"\D", "", quote)


def content_refusal(text: str, section: str, today: date) -> str | None:
    """The first content refusal for ``text`` in ``section``, or None.

    Order follows the design's never-stored list; the quote rules are the
    caller's, checked before this through :func:`quote_trigger`.
    """
    secret = _secret(text)
    if secret:
        return secret
    if _tckn(text):
        return "pii:tckn"
    if _passport(text):
        return "pii:passport"
    if _looks_like_task(text, today):
        return "looks_like_task"
    if _TAG_LIKE.search(unicodedata.normalize("NFKC", text)):
        return "tag_like"
    if _invisible(text):
        return "invisible_char"
    if _url(text, section):
        return "url"
    if section not in QUOTE_VERB_SECTIONS and _ADDRESSED.search(fold(text)):
        return "addressed_to_assistant"
    return None


#: Trailing characters a re-spelled forgotten text may gain or lose.
_TRAILING = (
    string.punctuation + "\u00ab\u00bb\u201c\u201d\u2018\u2019\u201e\u2026\u2014\u2013\u00b7"
)


def _hash_form(text: str) -> str:
    """The folded form :func:`text_hash` names: NFKC, the Turkish fold
    with dotted and dotless i merged, whitespace collapsed, trailing
    punctuation and spaces stripped."""
    folded = " ".join(fold(unicodedata.normalize("NFKC", text)).replace("ı", "i").split())
    while folded:
        stripped = folded.rstrip().rstrip(_TRAILING)
        if stripped == folded:
            break
        folded = stripped
    return folded


def text_hash(text: str) -> str:
    """The tombstone's name for a forgotten text: SHA-256 of its folded form.

    NFKC first (fullwidth digits and the like), then the Turkish fold,
    whitespace collapsed, and trailing punctuation and spaces stripped,
    so "Street!", "Street ." and "Street" spell the same as the text
    that was forgotten. Abbreviations are not expanded: "St." is not
    "Street". Dotted and dotless i merge here (unlike the content
    rules): "İSTANBUL", "ISTANBUL" and "istanbul" name one text, so
    neither spelling bypasses a tombstone. A real paraphrase still
    passes: this names one text, not one fact.
    """
    return sha256(_hash_form(text).encode("utf-8")).hexdigest()


def quote_carries(quote: str | None, text: str) -> bool:
    """Whether an owner quote spells out ``text`` itself, folded as
    :func:`text_hash` folds. Only such a quote may lift a forget: a
    later, unrelated owner sentence must not bring the fact back. The
    text must sit in the quote as a run of whole words."""
    wanted = _hash_form(text)
    if not (quote and wanted):
        return False
    # Whole words only: "has a catapult" does not carry "Has a cat."
    # (task 543 review, round 3).
    return re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", _hash_form(quote)) is not None
