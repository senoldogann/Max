"""Redaction of filled secrets from model-bound strings (task 310).

The canary is the point: a planted secret, in any of its forms, never
survives in a string the model reads — and ordinary text around it does.
"""

from maxd.vault.redaction import REDACTED, redact_text, secret_forms


def test_the_value_itself_is_redacted() -> None:
    assert redact_text("password is s3cret-value-123 here", ["s3cret-value-123"]) == (
        f"password is {REDACTED} here"
    )


def test_a_short_value_is_always_redacted() -> None:
    # A short secret is still a secret: the full value is redacted
    # however short it is, even inside another word; the minimum
    # length is only for derived forms.
    assert secret_forms("ab") == ("ab",)
    assert redact_text("the ab value", ["ab"]) == f"the {REDACTED} value"
    assert redact_text("about the lab", ["ab"]) == f"{REDACTED}out the l{REDACTED}"


def test_the_digits_only_form_is_not_redacted_for_a_password() -> None:
    # The digits inside a password are not a form of it: redacting
    # them over-redacts ordinary text ("2024") and works as an oracle.
    assert redact_text("code 3123 entered", ["s3cret-value-123"]) == "code 3123 entered"
    assert redact_text("the year 2024", ["s3cret-2024"]) == "the year 2024"


def test_the_spaced_and_dashed_card_forms_are_redacted() -> None:
    card = "4242424242424242"
    assert "4242 4242 4242 4242" in secret_forms(card)
    assert "4242-4242-4242-4242" in secret_forms(card)
    assert redact_text("card 4242 4242 4242 4242 charged", [card]) == f"card {REDACTED} charged"
    assert redact_text("card 4242-4242-4242-4242 charged", [card]) == f"card {REDACTED} charged"
    assert redact_text("card 4242424242424242 charged", [card]) == f"card {REDACTED} charged"


def test_forms_come_longest_first_so_nothing_is_half_masked() -> None:
    forms = secret_forms("4242424242424242")
    assert forms[0] == "4242 4242 4242 4242" or forms[0] == "4242-4242-4242-4242"
    assert forms == tuple(sorted(forms, key=len, reverse=True))


def test_the_url_encoded_forms_are_redacted() -> None:
    # A GET form submit puts the value in the URL, quote_plus-encoded.
    secret = "p@ss w/ord?"
    assert redact_text("https://shop.example/login?password=p%40ss+w%2Ford%3F", [secret]) == (
        f"https://shop.example/login?password={REDACTED}"
    )
    assert redact_text("https://shop.example/login?password=p%40ss%20w%2Ford%3F", [secret]) == (
        f"https://shop.example/login?password={REDACTED}"
    )


def test_the_encoded_forms_match_case_insensitively() -> None:
    # Percent-hex digits read either way: %2f and %2F are the same form.
    secret = "a/b"
    assert redact_text("path a%2Fb here", [secret]) == f"path {REDACTED} here"
    assert redact_text("path a%2fb here", [secret]) == f"path {REDACTED} here"
    assert redact_text("path a%2FB here", [secret]) == f"path {REDACTED} here"


def test_the_json_escaped_forms_are_redacted() -> None:
    # The snapshot escapes " and \\ the way JSON does, with
    # ensure_ascii on and off.
    secret = 'pa"ss\\word'
    assert redact_text('value pa\\"ss\\\\word shown', [secret]) == f"value {REDACTED} shown"
    assert redact_text("value café shown", ["café"]) == f"value {REDACTED} shown"
    assert redact_text("value caf\\u00e9 shown", ["café"]) == f"value {REDACTED} shown"


def test_unrelated_text_survives() -> None:
    assert redact_text("Hello Ada, welcome back", ["s3cret-value-123"]) == (
        "Hello Ada, welcome back"
    )


def test_redaction_is_idempotent() -> None:
    once = redact_text("leaked s3cret-value-123", ["s3cret-value-123"])
    assert redact_text(once, ["s3cret-value-123"]) == once


def test_several_secrets_redact_together() -> None:
    text = redact_text("first s3cret-value-123 then hunter2", ["s3cret-value-123", "hunter2"])
    assert text == f"first {REDACTED} then {REDACTED}"


def test_chromes_form_encoding_is_redacted() -> None:
    # Chrome's form encoding differs from Python's quote_plus: it
    # encodes "~" as "%7E" and leaves "*". A GET form submit leaves
    # the value in the URL in that form (second review, finding 4).
    assert redact_text("p=pa+ss%7Eword", ["pa ss~word"]) == "p=[redacted]"
    assert redact_text("p=Tr0ub4dor*%7Ex", ["Tr0ub4dor*~x"]) == "p=[redacted]"
    assert redact_text("p=pa+ss%7eword", ["pa ss~word"]) == "p=[redacted]"


def test_an_unquoted_url_token_is_redacted() -> None:
    # A value can reach a URL in an encoding no fixed form predicts
    # ("%20" for a space where the form encoding writes "+"), so a
    # URL-encoded token is redacted after unquote_plus when the
    # decoded token holds the value (second review, finding 4).
    assert redact_text("p=pa%20ss%7Eword", ["pa ss~word"]) == "p=[redacted]"
    assert redact_text("https://shop.example/login?p=pa%20ss%7Eword&next=2", ["pa ss~word"]) == (
        "https://shop.example/login?p=[redacted]&next=2"
    )


def test_a_non_utf8_encoding_is_not_covered() -> None:
    # A Latin-1 page encodes "ä" as %E4, not as the UTF-8 %C3%A4:
    # the bytes do not decode to the value under UTF-8, so the
    # redactor does not match them. The docs say non-UTF-8 charsets
    # are not covered (second review, finding 4).
    assert redact_text("p=p%E4ssw%F6rd-1", ["pässwörd-1"]) == "p=p%E4ssw%F6rd-1"


def test_url_tokens_do_not_over_redact_plain_text() -> None:
    # A token with no encoding evidence is left alone, and an
    # encoded token that decodes to something else survives.
    assert redact_text("100%+tax due", ["pa ss~word"]) == "100%+tax due"
    assert redact_text("p=pa%20ssword", ["pa ss~word"]) == "p=pa%20ssword"
