"""Redaction is no oracle, and a link's address is redacted before it is cut (task 639).

Found by the recheck of PR #565: ``redact_text`` masked any start of four or
more characters of a filled value written next to a "…", so a page that wrote
guesses next to an ellipsis learned from which ones were masked and recovered
a card number digit by digit; and ``browser_links`` and ``browser_find`` cut a
link's absolute address (a relative link takes the page's own address, which
the snapshot's redaction never saw) before redacting it, so an encoded
password in the page's URL showed 26 of its 28 characters.
"""

from urllib.parse import quote

from maxd.browser.driver.types import RawSnapshot
from maxd.browser.view.render import redacted_snapshot, render_find, render_links
from maxd.vault.redaction import CLIP_MARK, REDACTED, keep_head, redact_text

_CARD = "4111111111111234"
_PASSWORD = "Tr0ub4dor&3!horse(staple)x9Q"
#: What JavaScript's ``encodeURIComponent`` makes of it: ``!``, ``(`` and ``)`` stay,
#: a form none of the fixed encodings predicts.
_ENCODED = quote(_PASSWORD, safe="!'()*~-_.")


def _card(text: str) -> str:
    return redact_text(text, (_CARD,))


def _recover_by_masking(redact_one: str) -> str:
    """What a page learns writing ``known + digit + "…"`` and keeping the masked digit."""
    known = ""
    while len(known) < len(redact_one):
        hits = [
            digit
            for digit in "0123456789"
            if _card(f"x {known}{digit}{CLIP_MARK}") != f"x {known}{digit}{CLIP_MARK}"
        ]
        if len(hits) != 1:
            if len(known) < 3:
                # Below the guard's four characters nothing is masked; seed as the recheck did.
                known = redact_one[: len(known) + 1]
                continue
            return known
        known += hits[0]
    return known


def test_guesses_next_to_an_ellipsis_do_not_recover_a_card_number() -> None:
    assert len(_recover_by_masking(_CARD)) <= 3
    for size in range(1, len(_CARD)):
        guess = f"x {_CARD[:size]}{CLIP_MARK} and {CLIP_MARK}{_CARD[-size:]} y"
        assert _card(guess) == guess
    assert _card(f"x {_CARD}{CLIP_MARK}") == f"x {REDACTED}{CLIP_MARK}"


def test_a_kept_cut_drops_the_same_whether_or_not_its_tail_matches() -> None:
    matching = _card(keep_head("a" * 80 + _CARD, 90))
    other = _card(keep_head("a" * 80 + "9" * len(_CARD), 90))
    assert matching == other
    assert "4111" not in matching
    assert matching.endswith(CLIP_MARK)
    assert _card(keep_head("a" * 80 + _CARD + " tail" + "b" * 80, 120)).startswith(
        "a" * 80 + REDACTED
    )


def _page(href: str) -> RawSnapshot:
    # The link list cuts at 300 characters: 26 of the encoded value's 30 come before it.
    url = f"https://login.example/done?q={'x' * 240}&pw={_ENCODED}"
    return RawSnapshot(
        text=f'- link "Back to top" [ref=e2] [box=8,8,80,17]:\n  - /url: {href}',
        url=url,
        title="Done",
        viewport_width=1280,
        viewport_height=800,
        scroll_x=0,
        scroll_y=0,
        served_from=None,
        secret_refs=frozenset(),
    )


def _password(text: str) -> str:
    return redact_text(text, (_PASSWORD,))


def _shows_part(text: str) -> bool:
    return "Tr0ub4dor" in text


def test_a_link_address_is_redacted_before_the_link_list_cuts_it() -> None:
    snapshot = _page("#top")
    assert len(snapshot.url) > 300
    assert len(_ENCODED) == 30
    found = render_links(redacted_snapshot(snapshot, _password), 10, "n0nce", _password)
    assert not _shows_part(_password(found.text))
    assert f"&pw={REDACTED}" in found.text
    assert found.refs == ("e2",)


def test_a_link_address_is_redacted_before_link_search_cuts_or_matches_it() -> None:
    snapshot = redacted_snapshot(_page("#top"), _password)
    found = render_find(snapshot, "Back", "n0nce", _password)
    assert not _shows_part(_password(found.text))
    assert f"&pw={REDACTED}" in found.text
    assert "matching links" in found.text
    probe = render_find(snapshot, "pw=Tr0ub", "n0nce", _password)
    assert "0 matching links" in probe.text or "no matches" in probe.text
