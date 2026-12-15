"""Regression tests for the round-3 findings of review 528 (task 611).

Each test failed on the r3 head (ea7704ba). Findings 1 and 2 are IDN names
that handed their code to an ASCII lookalike; finding 3 is a real code the
N1 fix dropped when a sentence dash touched the domain.
"""

from datetime import UTC, datetime, timedelta

import pytest

from maxd.messages.codes import IncomingText, matching_codes, names_domain, names_page_host

_NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def _codes(message: str, host: str) -> tuple[str, ...]:
    text = IncomingText("Messages", "Service", _NOW - timedelta(minutes=1), message)
    return tuple(found.code for found in matching_codes((text,), _NOW, 10, host))


@pytest.mark.parametrize(
    ("message", "host"),
    [
        ("Ihr Code: 123456 f\u00fcr stra\u00dfe.de", "strasse.de"),
        ("Ihr Code: 123456 f\u00fcr STRA\u00dfE.DE", "strasse.de"),
        ("Ihr Code: 123456 f\u00fcr login.stra\u00dfe.de", "login.strasse.de"),
    ],
)
def test_a_sharp_s_name_does_not_match_its_casefolded_lookalike(message: str, host: str) -> None:
    """Review 528 r3, finding 1: ``casefold`` turned ``straße.de`` into
    ``strasse.de``, a different registrable domain from the browser's
    ``xn--strae-oqa.de``, so a genuine German text handed its code to
    whoever owns ``strasse.de``."""
    assert _codes(message, host) == ()
    assert not names_page_host(message, host)
    assert not names_domain(message, "strasse.de")


@pytest.mark.parametrize(
    ("message", "host"),
    [
        ("Your code 123456 col\u00b7legi.cat", "legi.cat"),
        (
            "\u30b7\u30e7\u30c3\u30d7\u30fbmybank.jp \u8a8d\u8a3c\u30b3\u30fc\u30c9 123456 code",
            "mybank.jp",
        ),
        (
            "\u30b7\u30e7\u30c3\u30d7\uff65mybank.jp \u8a8d\u8a3c\u30b3\u30fc\u30c9 123456 code",
            "mybank.jp",
        ),
        ("Your code 123456 for ab\u0375mybank.com", "mybank.com"),
        ("Your code 123456 for ab\u0387mybank.com", "mybank.com"),
        ("Your code 123456 for \u05e9\u05dc\u05d5\u05dd\u05f3mybank.com", "mybank.com"),
        ("Your code 123456 for \u05e9\u05dc\u05d5\u05dd\u05f4mybank.com", "mybank.com"),
        ("Your code 123456 for ab\u00b7mybank.com", "mybank.com"),
    ],
)
def test_contexto_punctuation_does_not_free_an_idn_tail(message: str, host: str) -> None:
    """Review 528 r3, finding 2: the IDNA CONTEXTO punctuation (U+00B7,
    U+0375, U+05F3, U+05F4, U+30FB, and U+0387 / U+FF65 that a browser
    maps onto them) sits inside a label, yet the tail after it counted as
    a name of its own, so ``col·legi.cat`` handed its code to ``legi.cat``."""
    assert _codes(message, host) == ()


@pytest.mark.parametrize(
    "message",
    [
        "Your code is 123456 for mybank.com\u2014do not share",
        "Your code is 123456 for mybank.com\u2013do not share",
        "Kod: 123456\u2014mybank.com",
        "Your code is 123456 for mybank.com\u2015do not share",
        "Your code is 123456 for mybank.com\ufe58do not share",
    ],
)
def test_a_sentence_dash_next_to_the_domain_keeps_the_code(message: str) -> None:
    """Review 528 r3, finding 3: the N1 fix looked through every Pd dash as
    if it sat inside a label, so an en or em dash between the domain and
    the next word dropped a real code that the r1 head had matched."""
    assert _codes(message, "mybank.com") == ("123456",)


@pytest.mark.parametrize(
    "message",
    [
        "Your code 123456 \u015firket\u2010mybank.com",
        "Your code 123456 \u015firket\u2011mybank.com",
        "Your code 123456 \u015firket\uff0dmybank.com",
        "Your code 123456 \u015firket\ufe63mybank.com",
    ],
)
def test_a_hyphen_lookalike_still_joins_an_idn_label(message: str) -> None:
    """Review 528 r3, finding 3: only the sentence dashes free the tail; the
    hyphen lookalikes a browser keeps inside a label (U+2010, U+2011,
    U+FE63, U+FF0D) still join it, as round 2's N1 fix requires."""
    assert _codes(message, "mybank.com") == ()


def test_uppercase_ascii_hosts_still_match() -> None:
    """Review 528 r3, finding 1: lowercasing only ASCII must keep the
    uppercase host a real text may carry."""
    assert _codes("Your MyBank code is 123456. MYBANK.COM", "login.mybank.com") == ("123456",)
