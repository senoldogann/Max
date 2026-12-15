"""Task 635: generic desktop input cannot infer its effect from visible labels."""

import asyncio
from pathlib import Path

from maxd.agent.tools.gate import ToolTarget
from support.policy_fixture import PolicyFixture


def test_tainted_desktop_input_asks_but_clean_input_and_observation_do_not(tmp_path: Path) -> None:
    """Use a harmless editor label and the real approval store, without dispatching input."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 0)
        fixture.set_policy("desktop_control", "allow")
        run = fixture.run("ask_risky")
        target = ToolTarget(
            "",
            "type",
            "AXTextArea",
            "Scratch note",
            app_bundle_id="com.example.editor",
            text="A line of test text",
        )
        observe = ToolTarget("", "look", app_bundle_id="com.example.editor")

        assert (await fixture.gate.check(run, "desktop_act", target)).allowed
        run.taint.mark()
        assert (await fixture.gate.check(run, "desktop_look", observe)).allowed
        assert not (await fixture.gate.check(run, "desktop_act", target)).allowed
        rows = fixture.store.list(["pending", "allowed", "denied", "expired"], 10)
        assert len(rows) == 1
        assert rows[0].tool == "desktop_act"

    asyncio.run(scenario())


def test_a_preapproved_desktop_plan_cannot_outlive_its_clean_context(tmp_path: Path) -> None:
    """A harmless plan selected before reading outside content must be checked again after it."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 0)
        fixture.set_policy("desktop_control", "allow")
        run = fixture.run("ask_risky")
        target = ToolTarget("", "focus", app_bundle_id="com.example.editor")
        decision = await fixture.gate.check(run, "desktop_act", target)
        assert decision.allowed
        live = decision.live
        assert live is not None
        assert live()
        run.taint.mark()
        assert not live()

    asyncio.run(scenario())


def test_tainted_extension_removal_has_a_card_with_its_identifier(tmp_path: Path) -> None:
    """The real gate must ask for a named test extension, without touching a browser."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 0)
        fixture.set_policy("web_browsing", "allow")
        run = fixture.run("ask_risky")
        extension_id = "a" * 32
        target = ToolTarget(extension_id, "remove", role="extension", name=extension_id)
        assert (await fixture.gate.check(run, "browser_extension_remove", target)).allowed
        run.taint.mark()
        assert not (await fixture.gate.check(run, "browser_extension_remove", target)).allowed
        rows = fixture.store.list(["pending", "allowed", "denied", "expired"], 10)
        assert len(rows) == 1
        assert rows[0].tool == "browser_extension_remove"
        assert extension_id in repr(rows[0].details)

    asyncio.run(scenario())


def test_tainted_desktop_card_normalizes_the_visible_control_name(tmp_path: Path) -> None:
    """Synthetic metadata uses an invisible glyph in a harmless scratch control label."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 0)
        fixture.set_policy("desktop_control", "allow")
        run = fixture.run("ask_risky")
        run.taint.mark()
        target = ToolTarget(
            "", "click", "AXButton", "Scratch\u034f note", app_bundle_id="com.example.editor"
        )
        assert not (await fixture.gate.check(run, "desktop_act", target)).allowed
        (card,) = fixture.store.list(["pending", "allowed", "denied", "expired"], 10)
        assert card.title_args.control == "Scratch note"
        assert "\u034f" not in repr(card.details)

    asyncio.run(scenario())


def test_tainted_desktop_card_shows_reviewable_text_but_not_known_secrets(tmp_path: Path) -> None:
    """The approval representation retains visible context, not a registered fixture secret."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 0)
        fixture.set_policy("desktop_control", "allow")
        run = fixture.run("ask_risky")
        run.taint.mark()
        secret = "sample-fixture-value"
        run.activity.add_secret(secret)
        target = ToolTarget(
            "",
            "type",
            "AXTextArea",
            "Scratch note",
            app_bundle_id="com.example.editor",
            text=f"Orange: {secret} in this note",
        )
        assert not (await fixture.gate.check(run, "desktop_act", target)).allowed
        (card,) = fixture.store.list(["pending", "allowed", "denied", "expired"], 10)
        assert card.title_key == "generic", "open the card before allowing input"
        value = next(row.value for row in card.details if row.label == "Typed text")
        assert "Orange: " in value
        assert " in this note" in value
        assert secret not in repr(card)
        assert any(row.label == "Status" for row in card.details)

    asyncio.run(scenario())


def test_overlong_tainted_desktop_text_is_not_approved_from_an_excerpt(tmp_path: Path) -> None:
    """An owner cannot approve what arrives cut off, so no card can authorize this input."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 0)
        fixture.set_policy("desktop_control", "allow")
        run = fixture.run("ask_risky")
        run.taint.mark()
        target = ToolTarget(
            "",
            "type",
            "AXTextArea",
            "Scratch note",
            app_bundle_id="com.example.editor",
            text="Visible text " * 60,
        )
        result = await fixture.gate.check(run, "desktop_act", target)
        assert not result.allowed
        assert "type it by hand" in result.reason
        assert fixture.store.list(["pending", "allowed", "denied", "expired"], 10) == []

    asyncio.run(scenario())
