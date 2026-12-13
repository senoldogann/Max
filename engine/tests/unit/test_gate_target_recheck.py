from dataclasses import replace
from pathlib import Path

from maxd.action_identity import ActionIdentity, matches_identity
from maxd.agent.gate import RiskCategory, classify
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.targets import classifier_target, risky_batch
from support.policy_fixture import PolicyFixture


def test_revalidation_is_exact_even_for_a_same_named_target_on_another_page() -> None:
    planned = ActionIdentity("https://example.test/one", "button", "Continue", ())
    assert matches_identity(planned, planned)
    assert not matches_identity(planned, replace(planned, surface="https://example.test/two"))
    assert not matches_identity(planned, replace(planned, name="Pay now"))
    assert not matches_identity(planned, replace(planned, role="link"))
    assert not matches_identity(planned, replace(planned, fields=("cc-number",)))


def test_a_risky_step_must_be_sent_alone_only_when_it_would_ask(tmp_path: Path) -> None:
    fixture = PolicyFixture(tmp_path, 3)
    gate = fixture.gate
    safe = ToolTarget("https://example.test/", "click", "button", "Continue")
    payment = ToolTarget(
        "https://example.test/", "click", "button", "Continue", fields=("card number",)
    )
    desktop = ToolTarget("", "click", "AXButton", "Send", app_bundle_id="com.apple.mail")
    ask_risky = fixture.run("ask_risky")
    full_auto = fixture.run("full_auto")
    assert not risky_batch(gate, ask_risky, "browser_act", [safe, safe])
    assert not risky_batch(gate, ask_risky, "browser_act", [payment])
    assert risky_batch(gate, ask_risky, "browser_act", [safe, payment])
    assert risky_batch(gate, ask_risky, "desktop_act", [desktop, desktop])
    # Full Auto never asks under Inherit, so its batches run whole.
    assert not risky_batch(gate, full_auto, "browser_act", [safe, payment])
    assert not risky_batch(gate, full_auto, "desktop_act", [desktop, desktop])
    # An explicit Ask applies in every mode.
    fixture.set_policy("payment", "ask")
    assert risky_batch(gate, full_auto, "browser_act", [safe, payment])
    # A Block is refused by the gate itself, not as a batch.
    fixture.set_policy("payment", "block")
    assert not risky_batch(gate, ask_risky, "browser_act", [safe, payment])


def test_typed_text_reaches_the_classifier_bounded_and_unlogged() -> None:
    target = ToolTarget("", "type", "AXTextArea", app_bundle_id="com.apple.Terminal", text="id\n")
    gate_target = classifier_target("desktop_act", target)

    assert classify(gate_target).category is RiskCategory.SYSTEM_SETTINGS
    assert "id\\n" not in repr(gate_target)

    long_text = "x" * 5000 + "\n"
    bounded = classifier_target(
        "desktop_act",
        ToolTarget("", "type", "AXTextArea", app_bundle_id="com.apple.Terminal", text=long_text),
    )
    assert len(bounded.typed_text) <= 4000
    # Truncation keeps the newline, so the commit still pauses.
    assert classify(bounded).category is RiskCategory.SYSTEM_SETTINGS
