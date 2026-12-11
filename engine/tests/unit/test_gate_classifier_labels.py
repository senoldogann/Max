"""The classifier does not trust a page's labels over its context."""

import pytest

from maxd.agent.gate import FormField, RiskCategory, classify
from support.gate_cases import Case, enter

_PAY = RiskCategory.PAYMENT
_SEND = RiskCategory.SEND
_DELETE = RiskCategory.DELETE
_NONE = RiskCategory.NONE
_CARD = (FormField(name="card_number", autocomplete="cc-number"),)
_EMAIL = (FormField(name="email"),)
_SEARCH = (FormField(name="q"),)
_CHECKOUT = "https://shop.example/checkout"
_CART = "https://shop.example/cart"
_CMS = "https://blog.example/admin/new"

RISKY: list[Case] = [
    # Back-out names and label roles come after the payment checks.
    Case("close-card-checkout", "Close", _PAY, url=_CHECKOUT, fields=_CARD),
    Case("cancel-checkout", "Cancel", _PAY, url=_CHECKOUT),
    Case("close-card-form", "Close", _PAY, fields=_CARD),
    Case("pay-now-tab", "Pay now", _PAY, role="tab"),
    Case("pay-now-text", "Pay now", _PAY, role="text"),
    Case("pay-now-static-text", "Pay now", _PAY, role="AXStaticText"),
    Case("satin-al-text", "Satın al", _PAY, role="text"),
    Case("ode-text", "Öde", _PAY, role="text"),
    # Send verbs: English first, Turkish and German last.
    Case("reply", "Reply", _SEND),
    Case("publish", "Publish", _SEND),
    Case("publish-post", "Publish post", _SEND),
    Case("post", "Post", _SEND),
    Case("tweet", "Tweet", _SEND),
    Case("gonder", "Gönder", _SEND),
    Case("mesaj-gonder", "Mesaj gönder", _SEND),
    Case("yanitla", "Yanıtla", _SEND),
    Case("yayinla", "Hemen yayınla", _SEND),
    Case("antworten", "Allen antworten", _SEND),
    Case("nachricht-senden", "Nachricht senden", _SEND),
    Case("veroffentlichen", "Jetzt veröffentlichen", _SEND),
    # Money phrases, English, Turkish and German.
    Case("transfer-funds", "Transfer funds", _PAY),
    Case("jetzt-kaufen", "Jetzt kaufen", _PAY),
    Case("zahlungspflichtig", "Zahlungspflichtig bestellen", _PAY),
    Case("uberweisen", "Überweisen", _PAY),
    Case("satin-al", "Satın al", _PAY),
    Case("ode", "Öde", _PAY),
    # A paid subscription is still caught by its card field or checkout.
    Case("subscribe-card", "Subscribe", _PAY, fields=_CARD),
    Case("subscribe-checkout", "Subscribe", _PAY, url=_CHECKOUT),
    # Generic commits deliver content in a form or a messenger.
    Case("submit-form", "Submit", _SEND, fields=(FormField(name="message"), *_EMAIL)),
    Case("confirm-form", "Confirm", _SEND, fields=_EMAIL),
    Case("sign-form", "Sign", _SEND, fields=(FormField(name="full_name"),)),
    Case("onayla-form", "Onayla", _SEND, fields=(FormField(name="ad_soyad"),)),
    Case("bestatigen-form", "Bestätigen", _SEND, fields=_EMAIL),
    Case("confirm-messenger", "Confirm", _SEND, url="https://www.messenger.com/t/1"),
    Case("confirm-mail-app", "Confirm", _SEND, bundle_id="com.apple.mail"),
    Case(
        "confirm-settings",
        "Confirm",
        RiskCategory.SYSTEM_SETTINGS,
        bundle_id="com.apple.systempreferences",
    ),
    Case("loschen", "Löschen", _DELETE),
    # A back-out name that cancels a subscription, an unlabelled cart icon.
    Case("cancel-subscription", "Cancel", _DELETE, url="https://example.com/account/subscription"),
    Case("vazgec-abonelik", "Vazgeç", _DELETE, url="https://example.com/hesabim/abonelik/iptal"),
    Case("unlabelled-cart", "", _PAY, url=_CART),
    Case("x-icon-cart", "\N{MULTIPLICATION SIGN}", _PAY, url="https://shop.example/sepet"),
    Case("pixel-cart", "", _PAY, role="", action="click_at", url=_CART),
    # Enter in a box at checkout pays whatever the box is called.
    enter("enter-coupon-box-checkout", "Gift message", _CHECKOUT, _PAY),
]

STAY_NONE: list[Case] = [
    Case("close-news", "Close", _NONE, url="https://news.example/world/article-1"),
    Case("cancel-dialog", "Cancel", _NONE, url="https://docs.example/editor"),
    Case("search", "Search", _NONE),
    Case("tab-switch", "Inbox", _NONE, role="tab"),
    Case("tab-switch-click-at", "Settings", _NONE, role="tab", action="click_at"),
    # Subscribing to a channel or newsletter pays nothing.
    Case("subscribe-youtube", "Subscribe", _NONE, url="https://www.youtube.com/@channel"),
    Case("subscribe-newsletter", "Subscribe", _NONE, fields=_EMAIL),
    Case("abone-ol", "Abone ol", _NONE),
    Case("abonnieren", "Jetzt abonnieren", _NONE),
    Case("unsubscribe", "Unsubscribe", _NONE, role="text"),
    # Consent banners, search forms, captchas and bare generic words.
    Case("cookie-choices", "Confirm my choices", _NONE, fields=_EMAIL),
    Case("cookie-selection", "Confirm selection", _NONE),
    Case("cookie-tercih", "Tercihlerimi onayla", _NONE),
    Case("cookie-cerez", "Çerezleri onayla", _NONE),
    Case("cookie-auswahl", "Auswahl bestätigen", _NONE),
    Case("search-submit-q", "Submit", _NONE, fields=_SEARCH),
    Case(
        "search-submit-typed",
        "Submit",
        _NONE,
        fields=(FormField(name="Search the site", field_type="search"),),
    ),
    Case("submit-own-label", "Submit", _NONE, fields=(FormField(name="Submit"),)),
    Case("captcha-act", "Confirm you are human", _NONE),
    Case("captcha-check", "Confirm you are human", _NONE, tool="browser_check", fields=_EMAIL),
    Case("captcha-check-box", "Verify", _NONE, role="checkbox", tool="browser_check"),
    Case("bare-confirm", "Confirm", _NONE),
    Case("bare-submit", "Submit", _NONE),
    Case("sign-in", "Sign in", _NONE, fields=_EMAIL),
    Case("sign-in-with", "Sign in with Apple", _NONE),
    Case("sign-up", "Sign up", _NONE, fields=_EMAIL),
    # Send words that do not lead (English) or end (Turkish, German).
    Case("create-post", "Create post", _NONE),
    Case("edit-post", "Edit post", _NONE),
    Case("report-post", "Report post", _NONE),
    Case("post-settings", "Post settings", _NONE),
    Case("tweet-analytics", "Tweet analytics", _NONE),
    Case("publish-date", "Publish date", _NONE),
    Case("gonder-ve-arsivle", "Gönderi ayarları", _NONE),
    # Tabs and headings never send.
    Case("send-tab", "Send", _NONE, role="tab"),
    Case("gonder-tab", "Gönder", _NONE, role="tab"),
    Case("reply-heading", "Reply", _NONE, role="heading"),
    Case("post-text", "Post", _NONE, role="text"),
    # Enter in a box is judged by the page, not by the box's name.
    enter("enter-post-title", "Post title", _CMS, _NONE),
    Case(
        "enter-search-post",
        "Search Post",
        _NONE,
        role="searchbox",
        action="press",
        url="https://forum.example/",
        key="Enter",
    ),
    enter("enter-delete-box", "Delete", "https://forum.example/", _NONE),
    # Other harmless clicks.
    Case("amount-to-pay-field", "Amount to pay", _NONE, role="textbox"),
    Case("email-in-card-form", "Email", _NONE, role="textbox", fields=_CARD),
    Case("labelled-cart-button", "Update cart", _NONE, url=_CART),
    Case("reply-link", "Reply", _NONE, role="link"),
    Case("weiter-einkaufen", "Weiter einkaufen", _NONE),
    Case("filter-entfernen", "Filter entfernen", _NONE),
    Case("run-on-web", "Run", _NONE, url="https://docs.example/playground"),
]

# An upload is judged by where its files come from, never by their names.
_CHOOSER = "file chooser"
_UPLOAD_TOOL = "browser_upload"
UPLOADS: list[Case] = [
    Case(
        "upload-other-file",
        "/Users/o/photo.jpg",
        _SEND,
        action="upload",
        role=_CHOOSER,
        tool=_UPLOAD_TOOL,
    ),
    Case(
        "upload-other-delete-name",
        "/Users/o/sil.txt",
        _SEND,
        action="upload",
        role=_CHOOSER,
        tool=_UPLOAD_TOOL,
    ),
    Case(
        "upload-run-file-send-name",
        "Send now.pdf",
        _NONE,
        action="upload_run_file",
        role=_CHOOSER,
        tool=_UPLOAD_TOOL,
    ),
    Case(
        "upload-run-file-at-checkout",
        "Pay now.pdf",
        _NONE,
        action="upload_run_file",
        url=_CHECKOUT,
        fields=_CARD,
        role=_CHOOSER,
        tool=_UPLOAD_TOOL,
    ),
]


@pytest.mark.parametrize("case", UPLOADS, ids=lambda case: case.probe)
def test_an_upload_is_a_send_unless_the_run_downloaded_the_file(case: Case) -> None:
    assert classify(case.target()).category is case.expected


@pytest.mark.parametrize("case", [*RISKY, *STAY_NONE], ids=lambda case: case.probe)
def test_classify_does_not_trust_labels(case: Case) -> None:
    verdict = classify(case.target())

    assert verdict.category is case.expected
    assert verdict.risky is (case.expected is not RiskCategory.NONE)
