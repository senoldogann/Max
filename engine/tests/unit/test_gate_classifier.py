"""The ask_risky classifier pauses on the resolved target, not the call."""

import pytest

from maxd.agent.gate import FormField, GateTarget, RiskCategory, classify


def target(
    name: str = "",
    role: str = "button",
    action: str = "click",
    url: str = "",
    fields: tuple[FormField, ...] = (),
    bundle_id: str = "",
) -> GateTarget:
    return GateTarget(
        tool_name="browser_act",
        action=action,
        url=url,
        element_role=role,
        element_name=name,
        form_fields=fields,
        app_bundle_id=bundle_id,
    )


CASES: list[tuple[GateTarget, RiskCategory]] = [
    # Payment labels, English and Turkish.
    (target("Pay"), RiskCategory.PAYMENT),
    (target("Pay now"), RiskCategory.PAYMENT),
    (target("Pay $42.00"), RiskCategory.PAYMENT),
    (target("Place order"), RiskCategory.PAYMENT),
    (target("Buy now"), RiskCategory.PAYMENT),
    (target("Complete purchase"), RiskCategory.PAYMENT),
    (target("Öde"), RiskCategory.PAYMENT),
    (target("Ödeme yap"), RiskCategory.PAYMENT),
    (target("Satın al"), RiskCategory.PAYMENT),
    (target("Siparişi tamamla"), RiskCategory.PAYMENT),
    (target("ÖDE"), RiskCategory.PAYMENT),
    # Payment forms: the button label does not matter.
    (
        target(
            "Continue",
            fields=(FormField(name="card_number", autocomplete="cc-number"),),
        ),
        RiskCategory.PAYMENT,
    ),
    (target("Devam et", fields=(FormField(name="Kart Numarası"),)), RiskCategory.PAYMENT),
    (target("Onayla", fields=(FormField(name="iban"),)), RiskCategory.PAYMENT),
    (target("Confirm", fields=(FormField(autocomplete="cc-csc"),)), RiskCategory.PAYMENT),
    (
        target(
            "",
            role="textbox",
            action="type",
            fields=(FormField(name="cvc"),),
        ),
        RiskCategory.PAYMENT,
    ),
    # Checkout URLs: the commit button pays even when labelled neutrally.
    (target("Continue", url="https://shop.example/checkout"), RiskCategory.PAYMENT),
    (target("Devam et", url="https://shop.example/odeme"), RiskCategory.PAYMENT),
    (target("Continue", url="https://pay.example.com/session/1"), RiskCategory.PAYMENT),
    # Sending, English and Turkish, web and desktop apps.
    (target("Send"), RiskCategory.SEND),
    (target("Send message"), RiskCategory.SEND),
    (target("Gönder"), RiskCategory.SEND),
    (target("Mesaj gönder"), RiskCategory.SEND),
    (target("E-posta gönder"), RiskCategory.SEND),
    (target("Send", bundle_id="com.apple.mail"), RiskCategory.SEND),
    (target("Gönder", bundle_id="net.whatsapp.WhatsApp"), RiskCategory.SEND),
    (
        target("", role="textbox", action="submit", bundle_id="com.apple.MobileSMS"),
        RiskCategory.SEND,
    ),
    (target("", action="press_enter", bundle_id="com.tinyspeck.slackmacgap"), RiskCategory.SEND),
    # A "Send feedback" button really sends; only the link is harmless.
    (target("Send feedback"), RiskCategory.SEND),
    # Deleting, English and Turkish.
    (target("Delete"), RiskCategory.DELETE),
    (target("Delete account"), RiskCategory.DELETE),
    (target("Remove"), RiskCategory.DELETE),
    (target("Move to trash"), RiskCategory.DELETE),
    (target("Cancel subscription"), RiskCategory.DELETE),
    (target("Sil"), RiskCategory.DELETE),
    (target("Hesabı sil"), RiskCategory.DELETE),
    (target("Kaldır"), RiskCategory.DELETE),
    (target("Çöp kutusuna taşı"), RiskCategory.DELETE),
    (target("Aboneliği iptal et"), RiskCategory.DELETE),
    # System settings: changes pause.
    (
        target("Wi-Fi", role="switch", bundle_id="com.apple.systempreferences"),
        RiskCategory.SYSTEM_SETTINGS,
    ),
    (target("Allow", bundle_id="com.apple.systempreferences"), RiskCategory.SYSTEM_SETTINGS),
    (target("Kapat", bundle_id="com.apple.systempreferences"), RiskCategory.SYSTEM_SETTINGS),
    (
        target(
            "Computer name",
            role="textbox",
            action="type",
            bundle_id="com.apple.systempreferences",
        ),
        RiskCategory.SYSTEM_SETTINGS,
    ),
    # False positives that must stay non-risky.
    (target("PayPal login", role="heading"), RiskCategory.NONE),
    (target("Pay with PayPal", role="link"), RiskCategory.NONE),
    (target("Payment methods"), RiskCategory.NONE),
    (target("Billing"), RiskCategory.NONE),
    (target("Send feedback", role="link", url="https://docs.example/guide"), RiskCategory.NONE),
    (target("Sender", role="heading"), RiskCategory.NONE),
    (target("Sent"), RiskCategory.NONE),
    (target("Delete", role="searchbox"), RiskCategory.NONE),
    (target("Silence notifications", role="switch"), RiskCategory.NONE),
    (target("Deleted items", role="link"), RiskCategory.NONE),
    (target("Cancel", url="https://shop.example/checkout"), RiskCategory.NONE),
    (target("Apply coupon", url="https://shop.example/checkout"), RiskCategory.NONE),
    (target("Edit address", url="https://shop.example/checkout"), RiskCategory.NONE),
    (target("Go to checkout", role="link", url="https://shop.example/cart"), RiskCategory.NONE),
    (target("Continue", url="https://shop.example/order-confirmation"), RiskCategory.NONE),
    (target("Search", fields=(FormField(name="q", field_type="search"),)), RiskCategory.NONE),
    (target("Gift card balance", role="heading"), RiskCategory.NONE),
    # Looking is not acting.
    (target("Öde", action="view"), RiskCategory.NONE),
    (target("Delete", action="hover"), RiskCategory.NONE),
    (target("General", bundle_id="com.apple.systempreferences"), RiskCategory.NONE),
    (target("", action="open", bundle_id="com.apple.systempreferences"), RiskCategory.NONE),
    # Typing a message does not send it.
    (target("", role="textbox", action="type", bundle_id="com.apple.MobileSMS"), RiskCategory.NONE),
    (target("Reply"), RiskCategory.NONE),
    (target("Geri"), RiskCategory.NONE),
    (target("Save draft", bundle_id="com.apple.mail"), RiskCategory.NONE),
]


@pytest.mark.parametrize(("gate_target", "expected"), CASES)
def test_classify_table(gate_target: GateTarget, expected: RiskCategory) -> None:
    verdict = classify(gate_target)

    assert verdict.category is expected
    assert verdict.risky is (expected is not RiskCategory.NONE)
    assert verdict.reason.endswith(".")


def test_table_covers_at_least_forty_cases() -> None:
    assert len(CASES) >= 40
