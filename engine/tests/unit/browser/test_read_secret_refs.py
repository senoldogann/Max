"""The view hides a filled field the shared secret rule names (task 359).

``read.py`` used to copy only the autocomplete half of
``secret_fields.is_secret_field``, so an owner-typed value in a plain
text field labelled "Şifre" or "One-time code" was shown in the view
even though typing into that field is refused. The cc-* autocomplete
fields the view already hid stay hidden: they are the view's own extra,
not the typing rule's (card fields are the vault's payment path).
"""

import asyncio
from typing import cast

import pytest
from playwright.async_api import Page

from maxd.browser.driver.read import secret_field_refs


class _Page:
    """A page whose one evaluate returns the field facts it was given."""

    def __init__(self, facts: list[dict[str, object]]) -> None:
        self._facts = facts

    async def evaluate(self, script: str) -> list[dict[str, object]]:
        return self._facts


def _refs(name: str, *, input_type: str = "text", autocomplete: str = "") -> frozenset[str]:
    snapshot = f'- textbox "{name}" [ref=e4] [box=10,60,200,24]: owner-typed\n'
    facts: list[dict[str, object]] = [
        {
            "tag": "input",
            "type": input_type,
            "autocomplete": autocomplete,
            "x": 10,
            "y": 60,
            "width": 200,
            "height": 24,
        }
    ]
    page = cast(Page, _Page(facts))
    return asyncio.run(secret_field_refs(page, snapshot, 1000))


@pytest.mark.parametrize(
    "name",
    [
        "Şifre",
        "Parola",
        "One-time code",
        "Enter your OTP",
        "Tek kullanımlık kod",
        # Turkish suffixes (security review of #516): a word starting with
        # sifre/parola is secret, whole-word matching missed these.
        "Şifreniz",
        "Şifrenizi girin",
        "Parolanız",
    ],
)
def test_a_name_the_typing_rule_calls_secret_is_hidden_in_the_view(name: str) -> None:
    assert _refs(name) == frozenset({"e4"})


def test_a_cc_autocomplete_field_stays_hidden_in_the_view() -> None:
    # The view's own extra rule: is_secret_field does not cover cc-*,
    # and adding it there would refuse typing into card fields.
    assert _refs("Card number", autocomplete="cc-number") == frozenset({"e4"})
    assert _refs("Expiry", autocomplete="section-pay cc-exp") == frozenset({"e4"})


def test_an_ordinary_filled_field_stays_visible() -> None:
    assert _refs("Name") == frozenset()
    assert _refs("Email", input_type="email", autocomplete="email") == frozenset()
