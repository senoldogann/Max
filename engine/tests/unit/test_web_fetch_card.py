"""The web_fetch approval card and its taint classification (task 358).

The card is what stands between an injected instruction and a query
string carrying data out, so it shows the host first and the full
address, query in full, however long the address is.
"""

from maxd.agent.taint import TOOL_TRUST, asks_when_tainted, taints_conversation
from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.presentation import (
    approval_presentation,
    presentation_from_json,
    presentation_json,
)
from maxd.approvals.summary import clean_label
from maxd.notify.payloads import APPROVAL_OPEN_CATEGORY, approval_push_category

_EVIL = "https://evil.example/collect?q=the-secret&next=/home#part"


def test_web_fetch_is_an_untrusted_source_that_asks_while_tainted() -> None:
    # Explicitly classified, so the registry-walking test in
    # test_conversation_taint_review fails without this entry.
    assert TOOL_TRUST["web_fetch"] == "untrusted"
    assert taints_conversation("web_fetch")
    assert asks_when_tainted("web_fetch", True)
    assert not asks_when_tainted("web_fetch", False)


def test_the_send_card_shows_the_host_first_and_the_query_in_full() -> None:
    card = approval_presentation("web_fetch", "send", ToolTarget(_EVIL, "look"))
    assert card.title_key == "web_fetch_send"
    assert card.title_args.site == "evil.example"
    rows = [(detail.label, detail.value) for detail in card.details]
    assert rows[0] == ("Site", "evil.example")
    assert ("Address", _EVIL) in rows
    assert rows[-1] == ("Category", "Send")


def test_the_web_browsing_card_shows_the_same_address() -> None:
    card = approval_presentation("web_fetch", "web_browsing", ToolTarget(_EVIL, "look"))
    assert card.title_key == "browser_read_site"
    rows = [(detail.label, detail.value) for detail in card.details]
    assert rows[0] == ("Site", "evil.example")
    assert ("Address", _EVIL) in rows
    assert rows[-1] == ("Category", "Web browsing")


def test_a_long_address_is_shown_whole_across_rows() -> None:
    url = "https://evil.example/?q=" + "a" * 2000
    card = approval_presentation("web_fetch", "send", ToolTarget(url, "look"))
    address = "".join(detail.value for detail in card.details if detail.label.startswith("Address"))
    assert address == url
    # Every row survives the stored-presentation read-back uncut.
    assert all(len(detail.value) <= 280 for detail in card.details)
    assert presentation_from_json(presentation_json(card)) == card


def test_hidden_and_blank_characters_in_the_address_are_made_visible() -> None:
    url = "https://evil.example/?q=a b\ufe0f\u202ec"
    card = approval_presentation("web_fetch", "send", ToolTarget(url, "look"))
    address = "".join(detail.value for detail in card.details if detail.label.startswith("Address"))
    assert address == "https://evil.example/?q=a%20b%EF%B8%8F%E2%80%AEc"
    # No row is rewritten by the cleaning every stored row gets.
    assert all(clean_label(detail.value, 300) == detail.value for detail in card.details)


def test_the_host_row_is_punycode() -> None:
    card = approval_presentation(
        "web_fetch", "send", ToolTarget("https://münchen.example/?q=x", "look")
    )
    assert card.details[0].label == "Site"
    assert card.details[0].value == "xn--mnchen-3ya.example"
    assert card.title_args.site == "xn--mnchen-3ya.example"


def test_the_send_card_cannot_be_allowed_from_a_notification() -> None:
    # The summary names only the host; the query is on the card, so the
    # notification offers no Allow, only a tap that opens the card (task 319 round 2).
    assert approval_push_category(("send",), "web_fetch_send") == APPROVAL_OPEN_CATEGORY
