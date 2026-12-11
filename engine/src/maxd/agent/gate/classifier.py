"""Classify a resolved action target for the ``ask_risky`` approval gate.

The gate pauses before paying, sending a message or mail, deleting, or
changing system settings. It classifies the resolved target (element name
and role, URL, form fields, app, key), not the bare tool call, so the same
``click`` is risky on "Öde" and harmless on "Geri". ``full_auto`` never
calls this: the mode switch lives in the gate, not here.

Decisions worth knowing:

- Links usually navigate, but a link styled as a button can commit, and
  in ``ask_risky`` a missed payment costs more than an extra tap. So a
  link whose name matches a payment or send commit phrase pauses like a
  button: "Pay now", "Place your order", "Siparişi onayla", "Ödeme
  yap", "Send" and "Gönder" links are risky. Links never pause on
  delete or system-settings phrases: a "Delete account" or "Hesabı sil"
  link leads to a confirmation screen, and an "Allow" / "İzin ver"
  link in System Settings only opens that setting's page.
- Navigation-style payment and send words on links stay harmless, by
  decision: "Pay with PayPal" / "PayPal ile öde" chooses a provider
  (login/choice; the provider's own confirmation follows), "Payment
  methods" / "Ödeme yöntemleri" and "Billing" / "Faturalandırma" open
  manage-or-view pages, "Go to checkout" / "Ödemeye git" only moves to
  the checkout whose button pauses, and a "Send feedback" / "Geri
  bildirim gönder" link on a docs page only opens the form whose
  button does send. "Deleted items" / "Silinen öğeler" views the
  trash. "Pay with ..." and "Send feedback" contain a commit word,
  so they are exempt phrases for links; the rest match no commit
  phrase under whole-token matching. A link's verdict comes from its name alone:
  being on a checkout page or in a payment form does not turn an
  "Edit" / "Düzenle" link into the payment.
- Non-actionable roles (heading, text, search box, ...) never pause on a
  click, even when their label contains a risky word: a search field
  labelled "Delete" deletes nothing.
- Viewing is not acting: opening System Settings or a checkout page is
  fine; toggling a setting or pressing the checkout button is not.
- Typing pauses only into a card, CVC or IBAN field itself; filling the
  e-mail or address fields of the same form does not.
- Matching is whole-token on lowercase ASCII, in Turkish and English, so
  "PayPal", "sender" and "silence" do not match "pay", "send" or "sil",
  while "ÖDE", "Ode" and "SIPARISI TAMAMLA" still match.
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlparse

from maxd.agent.gate import vocabulary as v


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
    """The resolved target of one tool call, as the gate sees it.

    ``key`` is the key a ``press`` action sends ("Enter", "Meta+Enter").
    """

    tool_name: str
    action: str
    url: str = ""
    element_role: str = ""
    element_name: str = ""
    form_fields: tuple[FormField, ...] = ()
    app_bundle_id: str = ""
    key: str = ""


@dataclass(frozen=True)
class RiskVerdict:
    risky: bool
    category: RiskCategory
    reason: str


_REASONS = {
    RiskCategory.PAYMENT: "This looks like a payment action.",
    RiskCategory.SEND: "This looks like it sends a message or mail.",
    RiskCategory.DELETE: "This looks like it deletes something.",
    RiskCategory.SYSTEM_SETTINGS: "This looks like it changes a system setting.",
    RiskCategory.NONE: "Nothing risky about this target.",
}


def _fold(text: str) -> str:
    """Lowercase ASCII tokens separated by single spaces ("İptal" -> "iptal")."""
    decomposed = unicodedata.normalize("NFKD", text).replace("ı", "i")
    stripped = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^0-9a-z]+", " ", stripped.casefold()).strip()


def _fold_all(phrases: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(_fold(phrase) for phrase in phrases)


def _compact(text: str) -> str:
    return _fold(text).replace(" ", "")


_BACK_OUT_NAMES = frozenset(_fold_all(v.BACK_OUT_NAMES))
_PAYMENT_PHRASES = _fold_all(v.PAYMENT_PHRASES)
_SEND_PHRASES = _fold_all(v.SEND_PHRASES)
_SEND_EXEMPT_TOKENS = frozenset(_fold(token) for token in v.SEND_EXEMPT_TOKENS)
_PAYMENT_LINK_NAVIGATION_PHRASES = _fold_all(v.PAYMENT_LINK_NAVIGATION_PHRASES)
_SEND_LINK_NAVIGATION_PHRASES = _fold_all(v.SEND_LINK_NAVIGATION_PHRASES)
_DELETE_PHRASES = _fold_all(v.DELETE_PHRASES)
_SETTINGS_PHRASES = _fold_all(v.SETTINGS_PHRASES)
_CHECKOUT_EDIT_PHRASES = _fold_all(v.CHECKOUT_EDIT_PHRASES)


def _matches_phrase(name: str, phrases: tuple[str, ...]) -> bool:
    padded = f" {name} "
    return any(f" {phrase} " in padded for phrase in phrases)


def _has_token(name: str, tokens: frozenset[str]) -> bool:
    return any(token in tokens for token in name.split())


def _verdict(category: RiskCategory) -> RiskVerdict:
    return RiskVerdict(
        risky=category is not RiskCategory.NONE,
        category=category,
        reason=_REASONS[category],
    )


def _role(raw_role: str) -> str:
    role = _compact(raw_role).removeprefix("ax")
    return v.ROLE_ALIASES.get(role, role)


def _is_payment_field_name(name: str) -> bool:
    compact = _compact(name)
    return bool(compact) and any(fragment in compact for fragment in v.PAYMENT_FIELD_FRAGMENTS)


def _has_payment_field(fields: tuple[FormField, ...]) -> bool:
    return any(
        field.autocomplete.strip().casefold() in v.PAYMENT_AUTOCOMPLETE
        or _is_payment_field_name(field.name)
        or _compact(field.field_type) in v.PAYMENT_FIELD_TYPES
        for field in fields
    )


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").casefold()


def _is_checkout_url(url: str) -> bool:
    host_labels = _host(url).split(".")
    if host_labels[0] in v.CHECKOUT_HOST_LABELS:
        return True
    segments = {
        _fold(segment).replace(" ", "-") for segment in urlparse(url).path.split("/") if segment
    }
    return bool(segments & v.CHECKOUT_PATH_SEGMENTS)


def _is_submit(action: str, key: str) -> bool:
    if action in v.SUBMIT_ACTIONS:
        return True
    key_tokens = _fold(key).split()
    return action == "press" and bool(key_tokens) and key_tokens[-1] in v.SUBMIT_KEYS


def _typing_verdict(target: GateTarget, bundle_id: str) -> RiskVerdict:
    if _is_payment_field_name(target.element_name):
        return _verdict(RiskCategory.PAYMENT)
    if bundle_id in v.SETTINGS_BUNDLE_IDS:
        return _verdict(RiskCategory.SYSTEM_SETTINGS)
    return _verdict(RiskCategory.NONE)


def _commit_verdict(
    target: GateTarget, action: str, role: str, name: str, submitting: bool
) -> RiskCategory:
    """The category of a click or submit on an actionable element."""
    if _has_payment_field(target.form_fields) or _matches_phrase(name, _PAYMENT_PHRASES):
        return RiskCategory.PAYMENT
    # A pixel press (click_at/drag_at) commits like a click on whatever
    # element the pixel resolved to, including an unlabelled one at checkout.
    pressing_button = role == "button" or (
        role == "" and action in {"click", "click at", "drag at"}
    )
    if (
        _is_checkout_url(target.url)
        and (pressing_button or submitting)
        and not _matches_phrase(name, _CHECKOUT_EDIT_PHRASES)
    ):
        return RiskCategory.PAYMENT
    if _matches_phrase(name, _DELETE_PHRASES) and not _has_token(name, v.DELETE_EXEMPT_TOKENS):
        return RiskCategory.DELETE
    if _matches_phrase(name, _SEND_PHRASES) and not _has_token(name, _SEND_EXEMPT_TOKENS):
        return RiskCategory.SEND
    return RiskCategory.NONE


def _link_category(name: str) -> RiskCategory:
    """The category of a link, from its name alone.

    A link styled as a button can pay or send, so those commit phrases
    pause; delete and system-settings phrases never do, because the
    link only leads to the screen that confirms or changes.
    """
    if _matches_phrase(name, _PAYMENT_PHRASES) and not _matches_phrase(
        name, _PAYMENT_LINK_NAVIGATION_PHRASES
    ):
        return RiskCategory.PAYMENT
    if (
        _matches_phrase(name, _SEND_PHRASES)
        and not _has_token(name, _SEND_EXEMPT_TOKENS)
        and not _matches_phrase(name, _SEND_LINK_NAVIGATION_PHRASES)
    ):
        return RiskCategory.SEND
    return RiskCategory.NONE


def _sends_on_submit(target: GateTarget, bundle_id: str) -> bool:
    """Return sends in a mail or message app even with no labelled button."""
    return bundle_id in v.MESSAGE_APP_BUNDLE_IDS or _host(target.url) in v.MESSAGE_HOSTS


def _changes_settings(action: str, role: str, name: str, bundle_id: str) -> bool:
    """Changes in System Settings pause; browsing its sidebar does not."""
    return bundle_id in v.SETTINGS_BUNDLE_IDS and (
        role in v.MUTATING_ROLES
        or action in v.SETTINGS_CHANGE_ACTIONS
        or _matches_phrase(name, _SETTINGS_PHRASES)
    )


def classify(target: GateTarget) -> RiskVerdict:
    """Return whether acting on ``target`` should pause for approval."""
    action = _fold(target.action)
    role = _role(target.element_role)
    name = _fold(target.element_name)
    bundle_id = target.app_bundle_id.strip().casefold()

    if action in v.PASSIVE_ACTIONS:
        return _verdict(RiskCategory.NONE)
    # "Kapat" backs out of a dialog, but in System Settings it turns
    # something off, so it only backs out outside Settings.
    if name in _BACK_OUT_NAMES and not (bundle_id in v.SETTINGS_BUNDLE_IDS and name == "kapat"):
        return _verdict(RiskCategory.NONE)
    if action in v.TYPING_ACTIONS:
        return _typing_verdict(target, bundle_id)
    # A link is judged by its name alone, however it is activated
    # (click or Enter on the focused link); see _link_category.
    if role == "link":
        return _verdict(_link_category(name))

    submitting = _is_submit(action, target.key)
    if role in v.PASSIVE_ROLES and not submitting:
        return _verdict(RiskCategory.NONE)
    category = _commit_verdict(target, action, role, name, submitting)
    if category is not RiskCategory.NONE:
        return _verdict(category)
    if submitting and _sends_on_submit(target, bundle_id):
        return _verdict(RiskCategory.SEND)
    if _changes_settings(action, role, name, bundle_id):
        return _verdict(RiskCategory.SYSTEM_SETTINGS)
    return _verdict(RiskCategory.NONE)
