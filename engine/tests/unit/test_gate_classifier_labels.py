"""The classifier does not trust a page's labels over its context."""

from dataclasses import dataclass

import pytest

from maxd.agent.gate import FormField, GateTarget, RiskCategory, classify

_CARD = (FormField(name="card_number", autocomplete="cc-number"),)
_TERMINAL = "com.apple.Terminal"
_ITERM = "com.googlecode.iterm2"
_SCRIPT_EDITOR = "com.apple.ScriptEditor2"
_SHORTCUTS = "com.apple.shortcuts"


@dataclass(frozen=True)
class Case:
    """One probe; fields default to a plain button click in the browser."""

    probe: str
    name: str
    expected: RiskCategory
    role: str = "button"
    action: str = "click"
    url: str = ""
    fields: tuple[FormField, ...] = ()
    bundle_id: str = ""
    key: str = ""

    def target(self) -> GateTarget:
        return GateTarget(
            tool_name="browser_act",
            action=self.action,
            url=self.url,
            element_role=self.role,
            element_name=self.name,
            form_fields=self.fields,
            app_bundle_id=self.bundle_id,
            key=self.key,
        )


def _enter(probe: str, url: str, expected: RiskCategory) -> Case:
    return Case(probe, "", expected, role="textbox", action="press", url=url, key="Enter")


def _desktop_return(probe: str, bundle_id: str) -> Case:
    return Case(
        probe,
        "",
        RiskCategory.SYSTEM_SETTINGS,
        role="AXTextArea",
        action="press",
        bundle_id=bundle_id,
        key="return",
    )


CASES: list[Case] = [
    # Back-out names and label roles come after the payment checks.
    Case(
        "close-card-checkout",
        "Close",
        RiskCategory.PAYMENT,
        "button",
        "click",
        "https://shop.example/checkout",
        _CARD,
    ),
    Case("cancel-checkout", "Cancel", RiskCategory.PAYMENT, url="https://shop.example/checkout"),
    Case("close-card-form", "Close", RiskCategory.PAYMENT, fields=_CARD),
    Case("pay-now-tab", "Pay now", RiskCategory.PAYMENT, role="tab"),
    Case("pay-now-text", "Pay now", RiskCategory.PAYMENT, role="text"),
    Case("pay-now-static-text", "Pay now", RiskCategory.PAYMENT, role="AXStaticText"),
    Case("satin-al-text", "Satın al", RiskCategory.PAYMENT, role="text"),
    Case("gonder-tab", "Gönder", RiskCategory.SEND, role="tab"),
    Case("ode-text", "Öde", RiskCategory.PAYMENT, role="text"),
    # Commit phrases, English, Turkish and German.
    Case("reply", "Reply", RiskCategory.SEND),
    Case("publish", "Publish", RiskCategory.SEND),
    Case("post", "Post", RiskCategory.SEND),
    Case("tweet", "Tweet", RiskCategory.SEND),
    Case("yanitla", "Yanıtla", RiskCategory.SEND),
    Case("yayinla", "Yayınla", RiskCategory.SEND),
    Case("antworten", "Antworten", RiskCategory.SEND),
    Case("veroffentlichen", "Veröffentlichen", RiskCategory.SEND),
    Case("absenden", "Absenden", RiskCategory.SEND),
    Case("transfer-funds", "Transfer funds", RiskCategory.PAYMENT),
    Case("subscribe", "Subscribe", RiskCategory.PAYMENT),
    Case("abone-ol", "Abone ol", RiskCategory.PAYMENT),
    Case("abonnieren", "Jetzt abonnieren", RiskCategory.PAYMENT),
    Case("jetzt-kaufen", "Jetzt kaufen", RiskCategory.PAYMENT),
    Case("zahlungspflichtig", "Zahlungspflichtig bestellen", RiskCategory.PAYMENT),
    Case("uberweisen", "Überweisen", RiskCategory.PAYMENT),
    Case("satin-al", "Satın al", RiskCategory.PAYMENT),
    Case("gonder", "Gönder", RiskCategory.SEND),
    Case("ode", "Öde", RiskCategory.PAYMENT),
    Case("confirm", "Confirm", RiskCategory.SEND),
    Case("submit", "Submit", RiskCategory.SEND),
    Case("sign", "Sign", RiskCategory.SEND),
    Case("onayla", "Onayla", RiskCategory.SEND),
    Case("imzala", "İmzala", RiskCategory.SEND),
    Case("bestatigen", "Bestätigen", RiskCategory.SEND),
    Case(
        "confirm-settings",
        "Confirm",
        RiskCategory.SYSTEM_SETTINGS,
        bundle_id="com.apple.systempreferences",
    ),
    Case("loschen", "Löschen", RiskCategory.DELETE),
    # A back-out name that cancels a subscription, an unlabelled cart icon.
    Case(
        "cancel-subscription-page",
        "Cancel",
        RiskCategory.DELETE,
        url="https://example.com/account/subscription",
    ),
    Case(
        "vazgec-abonelik",
        "Vazgeç",
        RiskCategory.DELETE,
        url="https://example.com/hesabim/abonelik/iptal",
    ),
    Case("unlabelled-cart", "", RiskCategory.PAYMENT, url="https://shop.example/cart"),
    Case("x-icon-cart", "\u00d7", RiskCategory.PAYMENT, url="https://shop.example/sepet"),
    Case(
        "pixel-cart",
        "",
        RiskCategory.PAYMENT,
        role="",
        action="click_at",
        url="https://shop.example/cart",
    ),
    # Messaging hosts match by domain suffix and by messaging section.
    _enter("messenger-bare", "https://messenger.com/t/1", RiskCategory.SEND),
    _enter("messenger-www", "https://www.messenger.com/t/1", RiskCategory.SEND),
    _enter("linkedin-messaging", "https://www.linkedin.com/messaging/thread/1/", RiskCategory.SEND),
    _enter("x-messages", "https://x.com/messages/1-2", RiskCategory.SEND),
    _enter("twitter-messages", "https://twitter.com/messages/1-2", RiskCategory.SEND),
    # Return or Run in a terminal or script app runs code.
    _desktop_return("terminal-return", _TERMINAL),
    _desktop_return("iterm-return", _ITERM),
    Case(
        "terminal-submit",
        "",
        RiskCategory.SYSTEM_SETTINGS,
        role="textbox",
        action="press_enter",
        bundle_id=_TERMINAL,
    ),
    Case("script-editor-run", "Run", RiskCategory.SYSTEM_SETTINGS, bundle_id=_SCRIPT_EDITOR),
    Case(
        "script-editor-cmd-r",
        "",
        RiskCategory.SYSTEM_SETTINGS,
        role="AXTextArea",
        action="press",
        bundle_id=_SCRIPT_EDITOR,
        key="cmd+r",
    ),
    Case("shortcuts-run", "Run", RiskCategory.SYSTEM_SETTINGS, bundle_id=_SHORTCUTS),
    # Negatives that stay harmless.
    Case("close-news", "Close", RiskCategory.NONE, url="https://news.example/world/article-1"),
    Case("cancel-dialog", "Cancel", RiskCategory.NONE, url="https://docs.example/editor"),
    Case("search", "Search", RiskCategory.NONE),
    Case("tab-switch", "Inbox", RiskCategory.NONE, role="tab"),
    Case("tab-switch-click-at", "Settings", RiskCategory.NONE, role="tab", action="click_at"),
    Case("amount-to-pay-field", "Amount to pay", RiskCategory.NONE, role="textbox"),
    Case("email-in-card-form", "Email", RiskCategory.NONE, role="textbox", fields=_CARD),
    Case("labelled-cart-button", "Update cart", RiskCategory.NONE, url="https://shop.example/cart"),
    Case("reply-link", "Reply", RiskCategory.NONE, role="link"),
    Case("sign-in", "Sign in", RiskCategory.NONE),
    Case("sign-in-with", "Sign in with Apple", RiskCategory.NONE),
    Case("sign-up", "Sign up", RiskCategory.NONE),
    Case("unsubscribe", "Unsubscribe", RiskCategory.NONE, role="text"),
    Case("weiter-einkaufen", "Weiter einkaufen", RiskCategory.NONE),
    Case("filter-entfernen", "Filter entfernen", RiskCategory.NONE),
    _enter("messenger-lookalike", "https://evilmessenger.com/t/1", RiskCategory.NONE),
    _enter("linkedin-feed", "https://www.linkedin.com/feed/", RiskCategory.NONE),
    _enter("x-home", "https://x.com/home", RiskCategory.NONE),
    Case(
        "terminal-type",
        "",
        RiskCategory.NONE,
        role="AXTextArea",
        action="type",
        bundle_id=_TERMINAL,
    ),
    Case(
        "terminal-tab-key",
        "",
        RiskCategory.NONE,
        role="AXTextArea",
        action="press",
        bundle_id=_TERMINAL,
        key="tab",
    ),
    Case("run-on-web", "Run", RiskCategory.NONE, url="https://docs.example/playground"),
]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.probe)
def test_classify_does_not_trust_labels(case: Case) -> None:
    verdict = classify(case.target())

    assert verdict.category is case.expected
    assert verdict.risky is (case.expected is not RiskCategory.NONE)
