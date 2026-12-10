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
