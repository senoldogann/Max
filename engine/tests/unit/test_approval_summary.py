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
