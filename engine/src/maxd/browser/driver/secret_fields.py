"""Decide whether a live field is one Max never types into.

The decision is pure: it takes only the field's own DOM facts (tag, type,
autocomplete, role, accessible name) and never the text to type or any
field value. The driver collects those facts in the element's own frame
just before typing, so a field that became a password field since the
snapshot is still refused.

Detection follows the logic of OpenBot's ``shared/recorder-masking.ts``
(``SENSITIVE_FIELD`` and the one-time-code patterns), MIT licensed; see
https://github.com/CopilotKit/OpenBot. Only the logic is ported: the word
lists below are our own English and Turkish words, written for this
product. Nothing is copied from ``@copilotkit/learning`` or from the
Bitwarden / Proton Pass lists.
"""

import re
import unicodedata
from dataclasses import dataclass

# Autocomplete tokens that mark a field as a credential or a one-time
# code, per the HTML standard; the attribute may carry a section token
# first, so any token counts.
_SECRET_AUTOCOMPLETE = frozenset({"current-password", "new-password", "one-time-code"})
# Whole words in an accessible name that mark a text field as a secret
# one. Our own English and Turkish words: a password, a passcode, a
# one-time code. Card words are not here: card fields are the vault's
# payment path, and the classifier already treats them as payment.
# "token", "secret" and "pin" are not here either: they catch developer
# fields the owner asks Max to fill, and "pin" also matches "PIN code"
# on map or delivery pages.
_SECRET_NAME_WORDS = frozenset(
    {
        "password",
        "passwd",
        "passcode",
        "otp",
        "totp",
        "hotp",
        "mfa",
        "2fa",
        "sifre",
        "parola",
    }
)
# Multi-word names that mark a text field as a secret one. All words
# are ASCII: names are normalized before matching (see _normalize), so
# "ŞİFRE" reads as "sifre" and "kullanımlık" as "kullanimlik".
_SECRET_NAME_PHRASES = (
    ("one", "time", "code"),
    ("two", "factor", "code"),
    ("verification", "code"),
    ("tek", "kullanimlik", "kod"),
    ("tek", "kullanimlik", "sifre"),
    ("iki", "faktorlu", "kod"),
    ("dogrulama", "kodu"),
    ("sms", "kodu"),
    ("onay", "kodu"),
)
# A code or PIN that belongs to one of these is a one-time code, even
# when the name does not spell the phrase out ("SMS code", "Auth PIN").
_CODE_COMPANIONS = frozenset(
    {
        "sms",
        "auth",
        "mfa",
        "login",
        "signin",
        "confirmation",
        "recovery",
        "backup",
        "onetime",
        "totp",
        "hotp",
        "dogrulama",
        "guvenlik",
    }
)
_CODE_WORDS = frozenset({"code", "kod", "pin"})
# Roles that take typed text.
_TEXT_ROLES = frozenset({"textbox", "searchbox"})
# Input types that take typed text.
_TEXT_INPUT_TYPES = frozenset({"", "text", "search", "email", "tel", "url"})

# Word characters except the underscore, so "2fa" stays one word while
# underscores and camelCase humps split words: "api_token" and
# "oneTimeCode" both read as words. Only a lowercase letter splits a
# hump, so "2FA" stays whole.
_WORDS: re.Pattern[str] = re.compile(r"[^\W_]+")
_CAMEL: re.Pattern[str] = re.compile(r"(?<=[a-z])(?=[A-Z])")


@dataclass(frozen=True)
class FieldFacts:
    """The DOM facts of one live field, read in its own frame."""

    tag: str
    input_type: str
    autocomplete: str
    role: str
    name: str


def is_secret_field(field: FieldFacts) -> bool:
    """Whether Max must refuse to type into this field.

    The DOM type and autocomplete decide first; the accessible name is a
    second signal for fields a page built as plain text inputs.
    """
    tag = field.tag.lower()
    input_type = field.input_type.lower()
    if tag == "input" and input_type == "password":
        return True
    if _SECRET_AUTOCOMPLETE & set(field.autocomplete.lower().split()):
        return True
    return _takes_text(field) and _name_says_secret(field.name)


def _takes_text(field: FieldFacts) -> bool:
    role = field.role.lower().split()[0] if field.role.split() else ""
    if role in _TEXT_ROLES:
        return True
    if field.tag.lower() == "textarea":
        return True
    return field.tag.lower() == "input" and field.input_type.lower() in _TEXT_INPUT_TYPES


# Turkish suffixes attach to the stem ("Şifreniz", "Parolanız"), so a
# word starting with one of these stems is secret even though the whole
# word is not in _SECRET_NAME_WORDS (security review of #516).
_SECRET_NAME_STEMS = ("sifre", "parola")


def _name_says_secret(name: str) -> bool:
    words = _words(name)
    word_set = set(words)
    if _SECRET_NAME_WORDS & word_set:
        return True
    if any(word.startswith(_SECRET_NAME_STEMS) for word in words):
        return True
    if any(_contains(words, phrase) for phrase in _SECRET_NAME_PHRASES):
        return True
    # A code or PIN paired with a one-time-code companion ("SMS code").
    return bool(_CODE_COMPANIONS & word_set) and bool(_CODE_WORDS & word_set)


def _words(name: str) -> list[str]:
    return _WORDS.findall(_normalize(_CAMEL.sub(" ", name)))


def _normalize(name: str) -> str:
    """Fold a field name to plain ASCII words for matching.

    ``casefold`` handles Turkish dotted capitals ("ŞİFRE" -> "şi̇fre"),
    NFKD plus stripping combining marks drops the accents ("ş" -> "s",
    "ö" -> "o"), and the dotless "ı" (U+0131, which NFKD does not
    decompose) maps to "i" explicitly. The word lists stay ASCII.
    """
    folded = unicodedata.normalize("NFKD", name.casefold())
    stripped = "".join(char for char in folded if not unicodedata.combining(char))
    return stripped.replace("ı", "i")


def _contains(words: list[str], phrase: tuple[str, ...]) -> bool:
    return any(
        words[start : start + len(phrase)] == list(phrase)
        for start in range(len(words) - len(phrase) + 1)
    )


__all__ = ["FieldFacts", "is_secret_field"]
