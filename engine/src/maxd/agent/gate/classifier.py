"""Classify a resolved action target for the ``ask_risky`` approval gate.

The gate pauses before paying, sending a message or mail, deleting, or
changing system settings. It classifies the resolved target (element name
and role, URL, form fields, app), not the bare tool call, so the same
``click`` is risky on "Öde" and harmless on "Geri".

Decisions worth knowing:

- Links navigate, they do not act. A "Send feedback" link on a docs page
  only opens a form, so it is not risky; the "Send feedback" button on
  that form does send, so it is. The same rule keeps "Delete account"
  links and "PayPal login" headings harmless.
- Non-actionable roles (heading, text, search box, ...) never pause,
  even when their label contains a risky word: a search field labelled
  "Delete" deletes nothing.
- Viewing is not acting: opening System Settings or a checkout page is
  fine; toggling a setting or pressing the checkout button is not.
- Keyword matching is whole-token, in Turkish and English, so "PayPal",
  "sender" and "silence" do not match "pay", "send" or "sil".
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlparse


class RiskCategory(StrEnum):
    PAYMENT = "payment"
    SEND = "send"
    DELETE = "delete"
    SYSTEM_SETTINGS = "system_settings"
    NONE = "none"


@dataclass(frozen=True)
class FormField:
    """One field of the form the target belongs to, if any."""

    name: str = ""
    field_type: str = ""
    autocomplete: str = ""


@dataclass(frozen=True)
class GateTarget:
    """The resolved target of one tool call, as the gate sees it."""

    tool_name: str
    action: str
    url: str = ""
    element_role: str = ""
    element_name: str = ""
    form_fields: tuple[FormField, ...] = ()
    app_bundle_id: str = ""


@dataclass(frozen=True)
class RiskVerdict:
    risky: bool
    category: RiskCategory
    reason: str


# Actions that only look, move focus or navigate within a page or app.
_PASSIVE_ACTIONS = frozenset(
    {"read", "view", "open", "navigate", "scroll", "hover", "focus", "screenshot", "wait"}
)
# Roles that cannot commit anything by themselves.
_PASSIVE_ROLES = frozenset(
    {
        "heading",
        "text",
        "statictext",
        "paragraph",
        "img",
        "image",
        "searchbox",
        "textbox",
        "combobox",
        "listbox",
        "tab",
        "link",
    }
)
# Roles whose press commits a change.
_MUTATING_ROLES = frozenset({"switch", "checkbox", "radio", "menuitemcheckbox", "menuitemradio"})

# Full element names that only back out of a flow.
_BACK_OUT_NAMES = frozenset(
    {
        "cancel",
        "back",
        "close",
        "dismiss",
        "not now",
        "geri",
        "vazgeç",
        "kapat",
        "şimdi değil",
    }
)

_PAYMENT_PHRASES = (
    "pay",
    "pay now",
    "buy",
    "buy now",
    "purchase",
    "place order",
    "confirm order",
    "complete order",
    "complete purchase",
    "confirm purchase",
    "öde",
    "ödeme yap",
    "ödemeyi tamamla",
    "satın al",
    "hemen al",
    "sipariş ver",
    "siparişi tamamla",
    "siparişi onayla",
)
_SEND_PHRASES = (
    "send",
    "send message",
    "send email",
    "send mail",
    "gönder",
    "mesaj gönder",
    "e-posta gönder",
    "eposta gönder",
    "mail gönder",
    "yolla",
)
_DELETE_PHRASES = (
    "delete",
    "remove",
    "erase",
    "trash",
    "move to trash",
    "cancel order",
    "cancel subscription",
    "clear history",
    "sil",
    "kaldır",
    "çöp kutusuna taşı",
    "siparişi iptal et",
    "aboneliği iptal et",
    "geçmişi temizle",
)
_SETTINGS_PHRASES = (
    "allow",
    "turn on",
    "turn off",
    "enable",
    "disable",
    "apply",
    "save changes",
    "izin ver",
    "aç",
    "kapat",
    "etkinleştir",
    "devre dışı bırak",
    "uygula",
    "değişiklikleri kaydet",
)

# Apps where a send button sends a message or mail to a person.
_MESSAGE_APP_BUNDLE_IDS = frozenset(
    {
        "com.apple.mail",
        "com.apple.mobilesms",
        "net.whatsapp.whatsapp",
        "org.telegram.desktop",
        "ru.keepcoder.telegram",
        "com.tinyspeck.slackmacgap",
    }
)
_SETTINGS_BUNDLE_IDS = frozenset({"com.apple.systempreferences", "com.apple.systemsettings"})

# Autocomplete tokens that only appear on payment forms.
_PAYMENT_AUTOCOMPLETE = frozenset(
    {"cc-number", "cc-csc", "cc-exp", "cc-exp-month", "cc-exp-year", "cc-type"}
)
# Compact (letters/digits only, diacritics folded) field-name fragments
# that identify card, CVC or IBAN inputs in English and Turkish.
_PAYMENT_FIELD_FRAGMENTS = (
    "cardnumber",
    "ccnumber",
    "creditcard",
    "debitcard",
    "kartnumarasi",
    "kredikarti",
    "cvc",
    "cvv",
    "securitycode",
    "guvenlikkodu",
    "iban",
)

# Buttons on a checkout page that edit the order instead of paying.
_CHECKOUT_EDIT_PHRASES = (
    "apply coupon",
    "apply promo",
    "coupon",
    "promo code",
    "kupon",
    "indirim kodu",
    "edit",
    "düzenle",
    "change address",
    "adresi değiştir",
)

_CHECKOUT_PATH_SEGMENTS = frozenset(
    {"checkout", "payment", "pay", "billing", "odeme", "place-order", "order-payment"}
)

_REASONS = {
    RiskCategory.PAYMENT: "This looks like a payment action.",
    RiskCategory.SEND: "This looks like it sends a message or mail.",
    RiskCategory.DELETE: "This looks like it deletes something.",
    RiskCategory.SYSTEM_SETTINGS: "This looks like it changes a system setting.",
    RiskCategory.NONE: "Nothing risky about this target.",
}


def _normalize(text: str) -> str:
    """Case-fold Turkish-aware and reduce to space-separated tokens."""
    folded = text.replace("İ", "i").replace("I", "ı").casefold()
    return re.sub(r"[^0-9a-zçğışöü]+", " ", folded).strip()


def _fold_ascii(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.replace("ı", "i"))
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _matches_phrase(normalized_name: str, phrases: tuple[str, ...]) -> bool:
    padded = f" {normalized_name} "
    return any(f" {_normalize(phrase)} " in padded for phrase in phrases)


def _verdict(category: RiskCategory) -> RiskVerdict:
    return RiskVerdict(
        risky=category is not RiskCategory.NONE,
        category=category,
        reason=_REASONS[category],
    )


def _has_payment_field(fields: tuple[FormField, ...]) -> bool:
    for field in fields:
        if field.autocomplete.strip().casefold() in _PAYMENT_AUTOCOMPLETE:
            return True
        compact = re.sub(r"[^0-9a-z]+", "", _fold_ascii(_normalize(field.name)))
        compact_type = re.sub(r"[^0-9a-z]+", "", _fold_ascii(_normalize(field.field_type)))
        if any(fragment in compact for fragment in _PAYMENT_FIELD_FRAGMENTS):
            return True
        if compact_type in {"ccnumber", "cccsc", "ccexp"}:
            return True
    return False


def _is_checkout_url(url: str) -> bool:
    parsed = urlparse(url)
    host_labels = _fold_ascii(parsed.hostname or "").split(".")
    if host_labels and host_labels[0] in {"pay", "checkout"}:
        return True
    segments = {
        _fold_ascii(_normalize(segment)).replace(" ", "-")
        for segment in parsed.path.split("/")
        if segment
    }
    return bool(segments & _CHECKOUT_PATH_SEGMENTS)


def classify(target: GateTarget) -> RiskVerdict:
    """Return whether acting on ``target`` should pause for approval."""
    action = _normalize(target.action)
    role = _normalize(target.element_role).replace(" ", "")
    role = role.removeprefix("ax")
    role = {"textfield": "textbox", "searchfield": "searchbox"}.get(role, role)
    name = _normalize(target.element_name)
    bundle_id = target.app_bundle_id.strip().casefold()

    if action in _PASSIVE_ACTIONS:
        return _verdict(RiskCategory.NONE)
    # "Kapat" backs out of a dialog, but in System Settings it turns
    # something off, so it only backs out outside Settings.
    if name in _BACK_OUT_NAMES and not (bundle_id in _SETTINGS_BUNDLE_IDS and name == "kapat"):
        return _verdict(RiskCategory.NONE)

    typing = action in {"type", "fill", "set value", "setvalue"}
    submitting = action in {"submit", "press enter", "pressenter", "enter"}

    # Paying: a payment form, a checkout page's commit button, or a
    # payment label. Typing card details counts; viewing the page was
    # already filtered out above.
    if role in _PASSIVE_ROLES and not typing and not submitting:
        return _verdict(RiskCategory.NONE)
    if _has_payment_field(target.form_fields):
        return _verdict(RiskCategory.PAYMENT)
    if typing:
        if bundle_id in _SETTINGS_BUNDLE_IDS:
            return _verdict(RiskCategory.SYSTEM_SETTINGS)
        return _verdict(RiskCategory.NONE)
    if _matches_phrase(name, _PAYMENT_PHRASES):
        return _verdict(RiskCategory.PAYMENT)
    if (
        _is_checkout_url(target.url)
        and (role in {"button", ""} or submitting)
        and not _matches_phrase(name, _CHECKOUT_EDIT_PHRASES)
    ):
        return _verdict(RiskCategory.PAYMENT)

    if _matches_phrase(name, _DELETE_PHRASES):
        return _verdict(RiskCategory.DELETE)

    # Sending: a send label anywhere, or submitting inside a mail or
    # message app (Return sends there even with no labelled button).
    if _matches_phrase(name, _SEND_PHRASES):
        return _verdict(RiskCategory.SEND)
    if submitting and bundle_id in _MESSAGE_APP_BUNDLE_IDS:
        return _verdict(RiskCategory.SEND)

    # System settings: only changes pause, not browsing the sidebar.
    if bundle_id in _SETTINGS_BUNDLE_IDS and (
        role in _MUTATING_ROLES
        or action in {"toggle", "set value", "setvalue"}
        or _matches_phrase(name, _SETTINGS_PHRASES)
    ):
        return _verdict(RiskCategory.SYSTEM_SETTINGS)

    return _verdict(RiskCategory.NONE)
