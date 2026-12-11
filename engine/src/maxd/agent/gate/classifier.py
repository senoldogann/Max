"""Classify a resolved action target for the ``ask_risky`` approval gate.

The gate pauses before paying, sending a message or mail, deleting, or
changing system settings. It classifies the resolved target (element name
and role, URL, form fields, app, key), not the bare tool call, so the same
``click`` is risky on "Öde" and harmless on "Geri". The approval gate
calls this in every mode: the category also decides which explicit Ask or
Block applies, and the mode switch lives in the gate, not here.

Decisions worth knowing:

- Page context beats page labels. A card field in the form, a checkout
  page or a money phrase makes a press a payment before any back-out
  name is trusted, so a "Close" or "Cancel" button at checkout pauses.
  "Cancel" on a subscription page counts as cancelling it, and an
  unlabelled button on a cart page (an icon that may buy or remove)
  pays like one at checkout. Unknown committing actions are not safe.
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
  bildirim gönder" or "Reply" link only opens the form whose button
  does send. "Deleted items" / "Silinen öğeler" views the trash.
  A link's verdict comes from its name alone: being on a checkout page
  or in a payment form does not turn an "Edit" / "Düzenle" link into
  the payment.
- Label roles (heading, text, image, tab) are judged by name like a
  link, because a custom widget can draw "Pay now" as a tab or as text.
  Input roles (text field, search box, ...) never pause on a click: a
  search field labelled "Delete" deletes nothing.
- "Confirm", "Submit" and "Sign" commit without saying what; with no
  payment, delete or settings context they count as send.
- Return, Run or Cmd+R in a terminal or script app runs code, which can
  change anything, so it counts as a system-settings change.
- Viewing is not acting: opening System Settings or a checkout page is
  fine; toggling a setting or pressing the checkout button is not.
- Typing pauses only into a card, CVC or IBAN field itself; filling the
  e-mail or address fields of the same form does not.
- Matching is whole-token on lowercase ASCII, in English, Turkish and
  German, so "PayPal", "sender" and "silence" do not match "pay", "send"
  or "sil", while "ÖDE", "Ode" and "SIPARISI TAMAMLA" still match.
"""

from dataclasses import dataclass
from enum import StrEnum

from maxd.agent.gate import vocabulary as v
from maxd.agent.gate.page import (
    is_cart_url,
    is_checkout_url,
    is_message_page,
    is_run_chord,
    is_subscription_url,
)
from maxd.agent.gate.text import compact, fold, fold_all, has_token, matches_phrase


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

_BACK_OUT_NAMES = frozenset(fold_all(v.BACK_OUT_NAMES))
_PAYMENT_PHRASES = fold_all(v.PAYMENT_PHRASES)
_SEND_PHRASES = fold_all(v.SEND_PHRASES)
_SEND_EXEMPT_TOKENS = frozenset(fold(token) for token in v.SEND_EXEMPT_TOKENS)
_PAYMENT_LINK_NAVIGATION_PHRASES = fold_all(v.PAYMENT_LINK_NAVIGATION_PHRASES)
_SEND_LINK_NAVIGATION_PHRASES = fold_all(v.SEND_LINK_NAVIGATION_PHRASES)
_DELETE_PHRASES = fold_all(v.DELETE_PHRASES)
_SETTINGS_PHRASES = fold_all(v.SETTINGS_PHRASES)
_CHECKOUT_EDIT_PHRASES = fold_all(v.CHECKOUT_EDIT_PHRASES)
_GENERIC_COMMIT_PHRASES = fold_all(v.GENERIC_COMMIT_PHRASES)
_GENERIC_COMMIT_EXEMPT_PHRASES = fold_all(v.GENERIC_COMMIT_EXEMPT_PHRASES)
_RUN_PHRASES = fold_all(v.RUN_PHRASES)
_PIXEL_PRESS_ACTIONS = frozenset({"click", "click at", "drag at"})


def _verdict(category: RiskCategory) -> RiskVerdict:
    return RiskVerdict(
        risky=category is not RiskCategory.NONE,
        category=category,
        reason=_REASONS[category],
    )


def _bundle(target: GateTarget) -> str:
    return target.app_bundle_id.strip().casefold()


def _role(raw_role: str) -> str:
    role = compact(raw_role).removeprefix("ax")
    return v.ROLE_ALIASES.get(role, role)


def _is_payment_field_name(name: str) -> bool:
    folded = compact(name)
    return bool(folded) and any(fragment in folded for fragment in v.PAYMENT_FIELD_FRAGMENTS)


def _has_payment_field(fields: tuple[FormField, ...]) -> bool:
    return any(
        field.autocomplete.strip().casefold() in v.PAYMENT_AUTOCOMPLETE
        or _is_payment_field_name(field.name)
        or compact(field.field_type) in v.PAYMENT_FIELD_TYPES
        for field in fields
    )


def _is_submit(action: str, key: str) -> bool:
    if action in v.SUBMIT_ACTIONS:
        return True
    key_tokens = fold(key).split()
    return action == "press" and bool(key_tokens) and key_tokens[-1] in v.SUBMIT_KEYS


def _typing_category(target: GateTarget) -> RiskCategory:
    if _is_payment_field_name(target.element_name):
        return RiskCategory.PAYMENT
    if _bundle(target) in v.SETTINGS_BUNDLE_IDS:
        return RiskCategory.SYSTEM_SETTINGS
    return RiskCategory.NONE


def _payment_category(
    target: GateTarget, action: str, role: str, name: str, submitting: bool
) -> RiskCategory:
    """Payment from the form, the page or the name, whatever else the label says."""
    if _has_payment_field(target.form_fields) or matches_phrase(name, _PAYMENT_PHRASES):
        return RiskCategory.PAYMENT
    # A pixel press (click_at/drag_at) commits like a click on whatever
    # element the pixel resolved to, including an unlabelled one at checkout.
    pressing_button = role == "button" or (role == "" and action in _PIXEL_PRESS_ACTIONS)
    if not (pressing_button or submitting) or matches_phrase(name, _CHECKOUT_EDIT_PHRASES):
        return RiskCategory.NONE
    if is_checkout_url(target.url):
        return RiskCategory.PAYMENT
    if pressing_button and name == "" and is_cart_url(target.url):
        return RiskCategory.PAYMENT
    return RiskCategory.NONE


def _link_category(name: str) -> RiskCategory:
    """The category of a link or a label, from its name alone.

    A link styled as a button can pay or send, so those commit phrases
    pause; delete and system-settings phrases never do, because the
    link only leads to the screen that confirms or changes.
    """
    if matches_phrase(name, _PAYMENT_PHRASES) and not matches_phrase(
        name, _PAYMENT_LINK_NAVIGATION_PHRASES
    ):
        return RiskCategory.PAYMENT
    if (
        matches_phrase(name, _SEND_PHRASES)
        and not has_token(name, _SEND_EXEMPT_TOKENS)
        and not matches_phrase(name, _SEND_LINK_NAVIGATION_PHRASES)
    ):
        return RiskCategory.SEND
    return RiskCategory.NONE


def _runs_script(target: GateTarget, action: str, name: str, submitting: bool) -> bool:
    """Return, Run or Cmd+R in a terminal or script app runs code."""
    return _bundle(target) in v.SCRIPT_APP_BUNDLE_IDS and (
        submitting
        or matches_phrase(name, _RUN_PHRASES)
        or (action == "press" and is_run_chord(target.key))
    )


def _changes_settings(action: str, role: str, name: str, bundle_id: str) -> bool:
    """Changes in System Settings pause; browsing its sidebar does not."""
    return bundle_id in v.SETTINGS_BUNDLE_IDS and (
        role in v.MUTATING_ROLES
        or action in v.SETTINGS_CHANGE_ACTIONS
        or matches_phrase(name, _SETTINGS_PHRASES)
    )


def _generic_commit_category(name: str, bundle_id: str) -> RiskCategory:
    """A bare "Confirm", "Submit" or "Sign": send, or a setting change in Settings."""
    if not matches_phrase(name, _GENERIC_COMMIT_PHRASES) or matches_phrase(
        name, _GENERIC_COMMIT_EXEMPT_PHRASES
    ):
        return RiskCategory.NONE
    if bundle_id in v.SETTINGS_BUNDLE_IDS:
        return RiskCategory.SYSTEM_SETTINGS
    return RiskCategory.SEND


def _commit_category(
    target: GateTarget, action: str, role: str, name: str, submitting: bool
) -> RiskCategory:
    """The category of a press or submit that is neither a payment nor a back-out."""
    bundle_id = _bundle(target)
    if matches_phrase(name, _DELETE_PHRASES) and not has_token(name, v.DELETE_EXEMPT_TOKENS):
        return RiskCategory.DELETE
    if matches_phrase(name, _SEND_PHRASES) and not has_token(name, _SEND_EXEMPT_TOKENS):
        return RiskCategory.SEND
    if submitting and (bundle_id in v.MESSAGE_APP_BUNDLE_IDS or is_message_page(target.url)):
        return RiskCategory.SEND
    if _changes_settings(action, role, name, bundle_id):
        return RiskCategory.SYSTEM_SETTINGS
    return _generic_commit_category(name, bundle_id)


def _backs_out(name: str, bundle_id: str) -> bool:
    """A back-out name, except "Kapat", which turns something off in Settings."""
    return name in _BACK_OUT_NAMES and not (bundle_id in v.SETTINGS_BUNDLE_IDS and name == "kapat")


def _control_category(
    target: GateTarget, action: str, role: str, name: str, submitting: bool
) -> RiskCategory:
    """The category of a click or submit on a control that can commit.

    Payment context is checked before any back-out name is trusted.
    """
    payment = _payment_category(target, action, role, name, submitting)
    if payment is not RiskCategory.NONE:
        return payment
    if _backs_out(name, _bundle(target)):
        if is_subscription_url(target.url):
            return RiskCategory.DELETE
        return RiskCategory.NONE
    return _commit_category(target, action, role, name, submitting)


def _category(target: GateTarget) -> RiskCategory:
    action = fold(target.action)
    role = _role(target.element_role)
    name = fold(target.element_name)
    if action in v.PASSIVE_ACTIONS:
        return RiskCategory.NONE
    if action in v.TYPING_ACTIONS:
        return _typing_category(target)
    # A link is judged by its name alone, however it is activated
    # (click or Enter on the focused link); see _link_category.
    if role == "link":
        return _link_category(name)
    submitting = _is_submit(action, target.key)
    # Return or Cmd+R in a terminal's text area runs code although the
    # area is an input, so this comes before the input-role exit.
    if _runs_script(target, action, name, submitting):
        return RiskCategory.SYSTEM_SETTINGS
    if not submitting and role in v.INPUT_ROLES:
        return RiskCategory.NONE
    if not submitting and role in v.LABEL_ROLES:
        return _link_category(name)
    return _control_category(target, action, role, name, submitting)


def classify(target: GateTarget) -> RiskVerdict:
    """Return whether acting on ``target`` should pause for approval."""
    return _verdict(_category(target))
