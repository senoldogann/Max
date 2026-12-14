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
- Label roles (heading, text, image, tab) pause on payment phrases
  only, because a custom widget can draw "Pay now" as a tab or as text,
  while a "Posts" tab sends nothing. Input roles (text field, search
  box, ...) never pause on a click: a search field labelled "Delete"
  deletes nothing. Enter in an input is judged by the page or app, not
  by the box's own name ("Post title", "Search posts").
- English send verbs count only as the first word ("Send message", not
  "Create post"); Turkish and German ones only as the last ("Mesaj
  gönder", "Nachricht senden").
- "Confirm", "Submit" and "Sign" commit without saying what. They count
  as send only in a form with a non-search field or on a messaging app
  or page, and as a setting change in System Settings. A cookie banner's
  "Confirm my choices" and anything ``browser_check`` presses do not.
- Return in a terminal, and Run or Cmd+R in a script app, runs code,
  which can change anything, so it counts as a system-settings change.
  Run words count only on buttons and menu items.
- Viewing is not acting: opening System Settings or a checkout page is
  fine; toggling a setting or pressing the checkout button is not.
- Opening or reading a browser page on the owner's own network (the
  router, a LAN admin panel, a service on the Mac) is System settings,
  not web browsing: the host is local by its URL, or the driver saw the
  page served from a local address. maxd's own ports are refused before
  the gate (see ``maxd.local_network``).
- Giving a page a file is a send unless the run downloaded that file
  itself and it goes back to the origin it came from
  (task 398); the file's name never changes that.
- Typing pauses only into a card, CVC or IBAN field itself; filling the
  e-mail or address fields of the same form does not. A typed newline
  pauses where Return commits: it runs the line in a terminal and sends in
  a messaging app or compose page. Elsewhere (Notes, a document, a script
  app, where Return only edits) it is just text.
- Matching is whole-token on lowercase ASCII, in English, Turkish and
  German, so "PayPal", "sender" and "silence" do not match "pay", "send"
  or "sil", while "ÖDE", "Ode" and "SIPARISI TAMAMLA" still match.
- A browser button no pattern reads is judged by its form
  (``gate/judge.py``): icon-only in a content form sends, in a search
  form it searches, and with no recognisable form — or a label in a
  language the vocabulary does not know, in a content form — the
  verdict is unknown, which asks instead of allowing. Desktop buttons
  and ``browser_check`` presses are not judged this way.
"""

from maxd.agent.gate import vocabulary as v
from maxd.agent.gate.judge import judge_form_click
from maxd.agent.gate.page import (
    is_cart_url,
    is_checkout_url,
    is_message_page,
    is_run_chord,
    is_subscription_url,
)
from maxd.agent.gate.text import compact, fold, fold_all, has_token, matches_phrase
from maxd.agent.gate.types import FormField, GateTarget, RiskCategory, RiskVerdict
from maxd.local_network import is_local_url

__all__ = ["FormField", "GateTarget", "RiskCategory", "RiskVerdict", "classify"]


_REASONS = {
    RiskCategory.PAYMENT: "This looks like a payment action.",
    RiskCategory.SEND: "This looks like it sends a message or mail.",
    RiskCategory.DELETE: "This looks like it deletes something.",
    RiskCategory.SYSTEM_SETTINGS: "This looks like it changes a system setting.",
    RiskCategory.UNKNOWN: "Max could not tell what this click does, so it asks first.",
    RiskCategory.NONE: "Nothing risky about this target.",
}

_BACK_OUT_NAMES = frozenset(fold_all(v.BACK_OUT_NAMES))
_PAYMENT_PHRASES = fold_all(v.PAYMENT_PHRASES)
_SEND_LEADING_VERBS = frozenset(fold_all(v.SEND_LEADING_VERBS))
_SEND_TRAILING_VERBS = frozenset(fold_all(v.SEND_TRAILING_VERBS))
_SEND_EXEMPT_TOKENS = frozenset(fold(token) for token in v.SEND_EXEMPT_TOKENS)
_PAYMENT_LINK_NAVIGATION_PHRASES = fold_all(v.PAYMENT_LINK_NAVIGATION_PHRASES)
_SEND_LINK_NAVIGATION_PHRASES = fold_all(v.SEND_LINK_NAVIGATION_PHRASES)
_DELETE_PHRASES = fold_all(v.DELETE_PHRASES)
_SETTINGS_PHRASES = fold_all(v.SETTINGS_PHRASES)
_CHECKOUT_EDIT_PHRASES = fold_all(v.CHECKOUT_EDIT_PHRASES)
_GENERIC_COMMIT_PHRASES = fold_all(v.GENERIC_COMMIT_PHRASES)
_GENERIC_COMMIT_EXEMPT_PHRASES = fold_all(v.GENERIC_COMMIT_EXEMPT_PHRASES)
_GENERIC_COMMIT_EXEMPT_TOKENS = frozenset(fold_all(tuple(v.GENERIC_COMMIT_EXEMPT_TOKENS)))
_RUN_PHRASES = fold_all(v.RUN_PHRASES)
_PIXEL_PRESS_ACTIONS = frozenset({"click", "click at", "drag at"})


def _verdict(category: RiskCategory) -> RiskVerdict:
    return RiskVerdict(category is not RiskCategory.NONE, category, _REASONS[category])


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
    bundle_id = _bundle(target)
    if bundle_id in v.SETTINGS_BUNDLE_IDS:
        return RiskCategory.SYSTEM_SETTINGS
    if "\n" in target.typed_text or "\r" in target.typed_text:
        if bundle_id in v.TERMINAL_BUNDLE_IDS:
            return RiskCategory.SYSTEM_SETTINGS
        if bundle_id in v.MESSAGE_APP_BUNDLE_IDS or is_message_page(target.url):
            return RiskCategory.SEND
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


def _names_send(name: str) -> bool:
    """An English send verb first or a Turkish or German one last.

    Not for a login code, and not when the English verb is a noun
    ("Post settings").
    """
    tokens = name.split()
    if not tokens or has_token(name, _SEND_EXEMPT_TOKENS):
        return False
    if tokens[0] in _SEND_LEADING_VERBS and not has_token(name, v.SEND_NOUN_TOKENS):
        return True
    return tokens[-1] in _SEND_TRAILING_VERBS


def _label_category(name: str) -> RiskCategory:
    """A label (heading, text, tab, image) pays by name; it never sends."""
    if matches_phrase(name, _PAYMENT_PHRASES) and not matches_phrase(
        name, _PAYMENT_LINK_NAVIGATION_PHRASES
    ):
        return RiskCategory.PAYMENT
    return RiskCategory.NONE


def _link_category(name: str) -> RiskCategory:
    """The category of a link, from its name alone.

    A link styled as a button can pay or send, so those commit phrases
    pause; delete and system-settings phrases never do, because the
    link only leads to the screen that confirms or changes.
    """
    payment = _label_category(name)
    if payment is not RiskCategory.NONE:
        return payment
    if _names_send(name) and not matches_phrase(name, _SEND_LINK_NAVIGATION_PHRASES):
        return RiskCategory.SEND
    return RiskCategory.NONE


def _runs_code(target: GateTarget, action: str, role: str, name: str, submitting: bool) -> bool:
    """Return in a terminal, or Run or Cmd+R in a script app, runs code."""
    bundle_id = _bundle(target)
    if bundle_id in v.TERMINAL_BUNDLE_IDS and submitting:
        return True
    if bundle_id not in v.TERMINAL_BUNDLE_IDS | v.SCRIPT_APP_BUNDLE_IDS:
        return False
    if role in v.RUN_ROLES and matches_phrase(name, _RUN_PHRASES):
        return True
    return bundle_id in v.SCRIPT_APP_BUNDLE_IDS and action == "press" and is_run_chord(target.key)


def _changes_settings(action: str, role: str, name: str, bundle_id: str) -> bool:
    """Changes in System Settings pause; browsing its sidebar does not."""
    return bundle_id in v.SETTINGS_BUNDLE_IDS and (
        role in v.MUTATING_ROLES
        or action in v.SETTINGS_CHANGE_ACTIONS
        or matches_phrase(name, _SETTINGS_PHRASES)
    )


def _is_generic_commit(name: str) -> bool:
    return (
        matches_phrase(name, _GENERIC_COMMIT_PHRASES)
        and not matches_phrase(name, _GENERIC_COMMIT_EXEMPT_PHRASES)
        and not has_token(name, _GENERIC_COMMIT_EXEMPT_TOKENS)
    )


def _is_search_field(field: FormField) -> bool:
    return compact(field.field_type) == "search" or has_token(
        fold(field.name), v.SEARCH_FIELD_TOKENS
    )


def _has_content_field(fields: tuple[FormField, ...], name: str) -> bool:
    """A form field other than a search box or the pressed control's own label."""
    return any(
        fold(field.name) not in {"", name} and not _is_search_field(field) for field in fields
    )


def _generic_commit_category(target: GateTarget, name: str, bundle_id: str) -> RiskCategory:
    """A bare "Confirm", "Submit" or "Sign", in a context where it delivers something."""
    if target.tool_name == "browser_check" or not _is_generic_commit(name):
        return RiskCategory.NONE
    if bundle_id in v.SETTINGS_BUNDLE_IDS:
        return RiskCategory.SYSTEM_SETTINGS
    if (
        bundle_id in v.MESSAGE_APP_BUNDLE_IDS
        or is_message_page(target.url)
        or _has_content_field(target.form_fields, name)
    ):
        return RiskCategory.SEND
    return RiskCategory.NONE


def _commit_category(
    target: GateTarget, action: str, role: str, name: str, submitting: bool
) -> RiskCategory:
    """The category of a press or submit that is neither a payment nor a back-out."""
    bundle_id = _bundle(target)
    if matches_phrase(name, _DELETE_PHRASES) and not has_token(name, v.DELETE_EXEMPT_TOKENS):
        return RiskCategory.DELETE
    if _names_send(name):
        return RiskCategory.SEND
    if submitting and (bundle_id in v.MESSAGE_APP_BUNDLE_IDS or is_message_page(target.url)):
        return RiskCategory.SEND
    if _changes_settings(action, role, name, bundle_id):
        return RiskCategory.SYSTEM_SETTINGS
    return _generic_commit_category(target, name, bundle_id)


def _backs_out(name: str, bundle_id: str) -> bool:
    """A back-out name, except "Kapat", which turns something off in Settings."""
    return name in _BACK_OUT_NAMES and not (bundle_id in v.SETTINGS_BUNDLE_IDS and name == "kapat")


def _judged_category(
    target: GateTarget, action: str, role: str, name: str, submitting: bool
) -> RiskCategory:
    """The form judge's verdict on a browser button no pattern read."""
    pressing = role == "button" or (role == "" and action in _PIXEL_PRESS_ACTIONS)
    if target.tool_name != "browser_act" or not pressing:
        return RiskCategory.NONE
    if action not in v.PRESS_ACTIONS and not submitting:
        return RiskCategory.NONE
    content = _has_content_field(target.form_fields, name)
    search_only = (
        bool(target.form_fields)
        and not content
        and any(_is_search_field(field) for field in target.form_fields)
    )
    return judge_form_click(
        target.element_name,
        name,
        content_form=content,
        search_only_form=search_only,
        in_form=bool(target.form_fields),
        control=role == "button",
    )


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
    commit = _commit_category(target, action, role, name, submitting)
    if commit is not RiskCategory.NONE:
        return commit
    return _judged_category(target, action, role, name, submitting)


def _opens_local_page(target: GateTarget, action: str) -> bool:
    """Opening or reading a browser page on the owner's own network."""
    return (
        target.tool_name.startswith("browser_")
        and action in v.PAGE_VISIT_ACTIONS
        and (target.local_network or is_local_url(target.url))
    )


def _category(target: GateTarget) -> RiskCategory:
    action = fold(target.action)
    role = _role(target.element_role)
    name = fold(target.element_name)
    if _opens_local_page(target, action):
        return RiskCategory.SYSTEM_SETTINGS
    if action in v.UPLOAD_ACTIONS:  # by where the files come from, never their names
        return RiskCategory.SEND
    if action in v.PASSIVE_ACTIONS:
        return RiskCategory.NONE
    if action in v.TYPING_ACTIONS:
        return _typing_category(target)
    # A link is judged by its name alone, however it is activated
    # (click or Enter on the focused link); see _link_category.
    if role == "link":
        return _link_category(name)
    submitting = _is_submit(action, target.key)
    # Return or Cmd+R in a terminal's or script's text area runs code
    # although the area is an input, so this comes before the input exit.
    if _runs_code(target, action, role, name, submitting):
        return RiskCategory.SYSTEM_SETTINGS
    if role in v.INPUT_ROLES | v.LABEL_ROLES:
        by_name = _label_category(name) if role in v.LABEL_ROLES else RiskCategory.NONE
        if by_name is not RiskCategory.NONE or not submitting:
            return by_name
        # Enter in a box or on a label is judged by the page or app, not
        # by its own name ("Post title", "Search posts").
        return _control_category(target, action, role, "", submitting)
    return _control_category(target, action, role, name, submitting)


def classify(target: GateTarget) -> RiskVerdict:
    """Return whether acting on ``target`` should pause for approval."""
    return _verdict(_category(target))
