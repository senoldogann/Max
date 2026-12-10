"""The ask_risky classifier pauses on the resolved target, not the call."""

import unicodedata
from dataclasses import dataclass

import pytest

from maxd.agent.gate import FormField, GateTarget, RiskCategory, classify

_SETTINGS = "com.apple.systempreferences"


@dataclass(frozen=True)
class Case:
    """One table row; fields default to a plain button click in the browser."""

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


CASES: list[Case] = [
    # Payment labels, English and Turkish, any case or spelling.
    Case("Pay", RiskCategory.PAYMENT),
    Case("Pay now", RiskCategory.PAYMENT),
    Case("Pay $42.00", RiskCategory.PAYMENT),
    Case("Place order", RiskCategory.PAYMENT),
    Case("Place your order", RiskCategory.PAYMENT),
    Case("CONFIRM ORDER", RiskCategory.PAYMENT),
    Case("Submit order", RiskCategory.PAYMENT),
    Case("Buy now", RiskCategory.PAYMENT),
    Case("Complete purchase", RiskCategory.PAYMENT),
    Case("Öde", RiskCategory.PAYMENT),
    Case("ÖDE", RiskCategory.PAYMENT),
    Case(unicodedata.normalize("NFD", "Öde"), RiskCategory.PAYMENT),
    Case("Ödeme yap", RiskCategory.PAYMENT),
    Case("Ödemeyi onayla", RiskCategory.PAYMENT),
    Case("Satın al", RiskCategory.PAYMENT),
    Case("Satin Al", RiskCategory.PAYMENT),
    Case("Sipariş ver", RiskCategory.PAYMENT),
    Case("Siparişi tamamla", RiskCategory.PAYMENT),
    Case("SIPARISI TAMAMLA", RiskCategory.PAYMENT),
    # Payment forms: the commit button pauses whatever its label.
    Case(
        "Continue",
        RiskCategory.PAYMENT,
        fields=(FormField(name="card_number", autocomplete="cc-number"),),
    ),
    Case("Devam et", RiskCategory.PAYMENT, fields=(FormField(name="Kart Numarası"),)),
    Case("Onayla", RiskCategory.PAYMENT, fields=(FormField(name="iban"),)),
    Case("Confirm", RiskCategory.PAYMENT, fields=(FormField(autocomplete="cc-csc"),)),
    Case(
        "CVC", RiskCategory.PAYMENT, role="textbox", action="type", fields=(FormField(name="cvc"),)
    ),
    # Checkout URLs: the commit button pays even when labelled neutrally.
    Case("Continue", RiskCategory.PAYMENT, url="https://shop.example/checkout"),
    Case("Onayla", RiskCategory.PAYMENT, url="https://shop.example/checkout"),
    Case("Devam et", RiskCategory.PAYMENT, url="https://shop.example/odeme"),
    Case("Continue", RiskCategory.PAYMENT, url="https://pay.example.com/session/1"),
    Case(
        "",
        RiskCategory.PAYMENT,
        role="textbox",
        action="press",
        key="Enter",
        url="https://shop.example/checkout",
    ),
    # Sending, English and Turkish, web and desktop apps.
    Case("Send", RiskCategory.SEND),
    Case("Send message", RiskCategory.SEND),
    Case("Gönder", RiskCategory.SEND),
    Case("GONDER", RiskCategory.SEND),
    Case("Mesaj gönder", RiskCategory.SEND),
    Case("E-posta gönder", RiskCategory.SEND),
    Case("Send", RiskCategory.SEND, bundle_id="com.apple.mail"),
    Case("Gönder", RiskCategory.SEND, bundle_id="net.whatsapp.WhatsApp"),
    Case("", RiskCategory.SEND, role="textbox", action="submit", bundle_id="com.apple.MobileSMS"),
    Case("", RiskCategory.SEND, action="press_enter", bundle_id="com.tinyspeck.slackmacgap"),
    Case(
        "",
        RiskCategory.SEND,
        role="textbox",
        action="press",
        key="Enter",
        url="https://web.whatsapp.com/",
    ),
    Case(
        "Message",
        RiskCategory.SEND,
        role="textbox",
        action="press",
        key="Meta+Enter",
        url="https://mail.google.com/",
    ),
    # A "Send feedback" button really sends; only the link is harmless.
    Case("Send feedback", RiskCategory.SEND),
    # Deleting, English and Turkish.
    Case("Delete", RiskCategory.DELETE),
    Case("Delete account", RiskCategory.DELETE),
    Case("Remove", RiskCategory.DELETE),
    Case("Move to trash", RiskCategory.DELETE),
    Case("Cancel subscription", RiskCategory.DELETE),
    Case("Sil", RiskCategory.DELETE),
    Case("SIL", RiskCategory.DELETE),
    Case("Hesabı sil", RiskCategory.DELETE),
    Case("Kaldır", RiskCategory.DELETE),
    Case("Çöp kutusuna taşı", RiskCategory.DELETE),
    Case("Aboneliği iptal et", RiskCategory.DELETE),
    # System settings: changes pause.
    Case("Wi-Fi", RiskCategory.SYSTEM_SETTINGS, role="switch", bundle_id=_SETTINGS),
    Case("Dark", RiskCategory.SYSTEM_SETTINGS, role="AXRadioButton", bundle_id=_SETTINGS),
    Case("Allow", RiskCategory.SYSTEM_SETTINGS, bundle_id=_SETTINGS),
    Case("Kapat", RiskCategory.SYSTEM_SETTINGS, bundle_id=_SETTINGS),
    Case(
        "Computer name",
        RiskCategory.SYSTEM_SETTINGS,
        role="textbox",
        action="type",
        bundle_id=_SETTINGS,
    ),
    # False positives that must stay non-risky.
    Case("PayPal login", RiskCategory.NONE, role="heading"),
    Case("Pay with PayPal", RiskCategory.NONE, role="link"),
    Case("Payment methods", RiskCategory.NONE),
    Case("Billing", RiskCategory.NONE),
    Case("Send feedback", RiskCategory.NONE, role="link", url="https://docs.example/guide"),
    Case("Sender", RiskCategory.NONE, role="heading"),
    Case("Sent", RiskCategory.NONE),
    Case("Send code", RiskCategory.NONE),
    Case("Doğrulama kodu gönder", RiskCategory.NONE),
    Case("Delete", RiskCategory.NONE, role="searchbox"),
    Case("Remove filter", RiskCategory.NONE),
    Case("Filtreyi kaldır", RiskCategory.NONE),
    Case("Silence notifications", RiskCategory.NONE, role="switch"),
    Case("Deleted items", RiskCategory.NONE, role="link"),
    Case("Cancel", RiskCategory.NONE, url="https://shop.example/checkout"),
    Case("Apply coupon", RiskCategory.NONE, url="https://shop.example/checkout"),
    Case("Edit address", RiskCategory.NONE, url="https://shop.example/checkout"),
    Case("Go to checkout", RiskCategory.NONE, role="link", url="https://shop.example/cart"),
    Case("Continue", RiskCategory.NONE, url="https://shop.example/order-confirmation"),
    Case("Search", RiskCategory.NONE, fields=(FormField(name="q", field_type="search"),)),
    Case("Gift card balance", RiskCategory.NONE, role="heading"),
    Case("Sepete ekle", RiskCategory.NONE),
    # Filling the rest of a payment form is not paying.
    Case(
        "Email",
        RiskCategory.NONE,
        role="textbox",
        action="type",
        fields=(FormField(name="cardnumber"),),
    ),
    # Looking is not acting.
    Case("Öde", RiskCategory.NONE, action="view"),
    Case("Delete", RiskCategory.NONE, action="hover"),
    Case("", RiskCategory.NONE, role="", action="look", url="https://shop.example/checkout"),
    Case("", RiskCategory.NONE, role="", action="wait_for", url="https://shop.example/checkout"),
    Case("General", RiskCategory.NONE, bundle_id=_SETTINGS),
    Case("", RiskCategory.NONE, action="open", bundle_id=_SETTINGS),
    # Typing a message does not send it.
    Case("", RiskCategory.NONE, role="textbox", action="type", bundle_id="com.apple.MobileSMS"),
    Case(
        "",
        RiskCategory.NONE,
        role="textbox",
        action="press",
        key="Tab",
        url="https://web.whatsapp.com/",
    ),
    Case("Reply", RiskCategory.NONE),
    Case("Geri", RiskCategory.NONE),
    Case("Save draft", RiskCategory.NONE, bundle_id="com.apple.mail"),
]


@pytest.mark.parametrize(
    "case", CASES, ids=lambda case: f"{case.name or case.action}-{case.expected}"
)
def test_classify_table(case: Case) -> None:
    verdict = classify(case.target())

    assert verdict.category is case.expected
    assert verdict.risky is (case.expected is not RiskCategory.NONE)
    assert verdict.reason.endswith(".")
