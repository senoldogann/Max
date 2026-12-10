from dataclasses import replace

from maxd.action_identity import ActionIdentity, matches_identity
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.targets import risky_batch


def test_revalidation_is_exact_even_for_a_same_named_target_on_another_page() -> None:
    planned = ActionIdentity("https://example.test/one", "button", "Continue", ())
    assert matches_identity(planned, planned)
    assert not matches_identity(planned, replace(planned, surface="https://example.test/two"))
    assert not matches_identity(planned, replace(planned, name="Pay now"))
    assert not matches_identity(planned, replace(planned, role="link"))
    assert not matches_identity(planned, replace(planned, fields=("cc-number",)))


def test_one_risky_target_must_be_sent_alone_in_every_mode() -> None:
    safe = ToolTarget("https://example.test/", "click", "button", "Continue")
    payment = ToolTarget(
        "https://example.test/", "click", "button", "Continue", fields=("card number",)
    )
    desktop = ToolTarget("", "click", "AXButton", "Send", app_bundle_id="com.apple.mail")
    assert not risky_batch("browser_act", [safe, safe])
    assert not risky_batch("browser_act", [payment])
    assert risky_batch("browser_act", [safe, payment])
    assert risky_batch("desktop_act", [desktop, desktop])
