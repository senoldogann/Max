from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.summary import approval_summary, target_details


def test_summary_uses_punycode_and_quotes_only_resolved_labels() -> None:
    target = ToolTarget(
        "https://tést.example/path?password=ALPHA",
        "click",
        "button",
        'Pay "now"\n\u202e',
        app_bundle_id="test.mac",
        key="Return",
        text="secret input",
    )
    details = target_details(target)
    result = approval_summary("payment", details)
    assert 'host "xn--tst-bma.example"' in result
    assert 'name "Pay \\"now\\""' in result
    assert 'key "Return"' in result
    assert "typed text (12 characters; contents hidden)" in result
    assert "\n" not in result and "\u202e" not in result
    assert "ALPHA" not in str(details) and "secret input" not in str(details)


def test_a_browser_folded_host_is_shown_as_the_browser_opens_it() -> None:
    """review-553 finding 1: the card named the IDNA 2003 host, while a
    browser folds with UTS 46 and opens 127.0.0.1."""
    target = ToolTarget("https://127.0.0.1\u3164/", "click")
    details = target_details(target)
    assert details["host"] == "127.0.0.1"
    assert 'host "127.0.0.1"' in approval_summary("web_browsing", details)


def test_a_lookalike_host_is_shown_as_punycode() -> None:
    """Security review of PR 628: the card decoded ``xn--pple-43d.com`` to a
    Cyrillic ``\u0430pple.com``, which reads as apple.com."""
    target = ToolTarget("https://xn--pple-43d.com/checkout", "click")
    details = target_details(target)
    assert details["host"] == "xn--pple-43d.com"
    assert 'host "xn--pple-43d.com"' in approval_summary("payment", details)
    unicode_target = ToolTarget("https://\u0430pple.com/checkout", "click")
    assert target_details(unicode_target)["host"] == "xn--pple-43d.com"


def test_a_fill_summary_names_the_saved_login() -> None:
    """Task 359: the fill card's sentence names the entry label, the
    username and the host; without a username it names label and host."""
    target = ToolTarget(
        "https://shop.example/login",
        "fill_secret",
        "textbox",
        "Password",
        fill_entry_label="Shop login",
        fill_username="ada",
        fill_field_ref="e5",
    )
    assert approval_summary("web_browsing", target_details(target)) == (
        "Fill the saved password for Shop login (ada) on shop.example"
    )
    anonymous = ToolTarget(
        "https://shop.example/login",
        "fill_secret",
        "textbox",
        "Password",
        fill_entry_label="Shop login",
        fill_field_ref="e5",
    )
    assert approval_summary("web_browsing", target_details(anonymous)) == (
        "Fill the saved password for Shop login on shop.example"
    )
