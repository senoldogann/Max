"""Unit tests: the pure secret-field decision, no browser involved."""

import pytest

from maxd.browser.driver.secret_fields import FieldFacts, is_secret_field


def field(**overrides: str) -> FieldFacts:
    facts = {
        "tag": "input",
        "input_type": "text",
        "autocomplete": "",
        "role": "",
        "name": "Name",
    }
    facts.update(overrides)
    return FieldFacts(**facts)


@pytest.mark.parametrize(
    "facts",
    [
        field(input_type="password"),
        field(input_type="PASSWORD"),
        field(input_type="password", autocomplete="current-password"),
        field(autocomplete="current-password"),
        field(autocomplete="new-password"),
        field(autocomplete="one-time-code"),
        field(autocomplete="section-login one-time-code"),
        field(name="Password"),
        field(name="One-time code"),
        field(name="Verification code"),
        field(name="Enter your OTP"),
        field(name="Passcode"),
        field(name="SMS code"),
        field(name="SMS kodu"),
        field(name="Onay kodu"),
        field(name="Auth PIN"),
        field(name="2FA code"),
        field(name="Şifre"),
        field(name="ŞİFRE"),
        field(name="Parola"),
        field(name="Tek kullanımlık kod"),
        field(name="Tek KULLANIMLIK kod"),
        field(name="Doğrulama kodu"),
        field(name="Tek kullanımlık şifre"),
        field(tag="textarea", name="Password"),
        field(tag="div", role="textbox", name="Password"),
    ],
)
def test_secret_field_is_refused(facts: FieldFacts) -> None:
    assert is_secret_field(facts)


@pytest.mark.parametrize(
    "facts",
    [
        field(),
        field(name="Email", input_type="email"),
        field(name="Search", input_type="search"),
        field(name="Search passwords"),
        field(name="Promo code"),
        field(name="Zip code"),
        field(name="Cardholder name"),
        field(name="Ad Soyad"),
        # Card fields are the vault's payment path, not this refusal.
        field(name="Card number"),
        field(name="Credit card"),
        field(name="Security code"),
        field(name="Güvenlik kodu"),
        field(name="CVC"),
        # "token", "secret" and "pin" as single words catch developer
        # fields the owner asks Max to fill, and "PIN code" on map or
        # delivery pages; only the companion forms stay refused.
        field(name="API token"),
        field(name="apiToken"),
        field(name="Enter your secret answer"),
        field(name="PIN code"),
        field(name="PIN"),
        field(name="Show password", tag="button", role="button"),
        field(name="Password", tag="input", input_type="checkbox"),
        field(autocomplete="username"),
    ],
)
def test_ordinary_field_is_allowed(facts: FieldFacts) -> None:
    assert not is_secret_field(facts)


def test_autocomplete_refuses_even_without_a_text_role() -> None:
    # A one-time-code field keeps its autocomplete even when the page
    # gives it no textbox role; the DOM signal alone decides.
    assert is_secret_field(field(autocomplete="one-time-code", role=""))
    assert is_secret_field(field(autocomplete="new-password", tag="input", input_type="hidden"))
