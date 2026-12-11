"""The approval card presentation: one pure mapping per gated tool."""

import pytest

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.presentation import (
    approval_presentation,
    presentation_from_stored,
    presentation_json,
)
from maxd.approvals.types import ApprovalCategory
from maxd.json_types import JsonObject


def _rows(tool: str, category: ApprovalCategory, target: ToolTarget) -> dict[str, str]:
    return {d.label: d.value for d in approval_presentation(tool, category, target).details}


def test_browser_act_shows_site_button_and_field_names_only() -> None:
    target = ToolTarget(
        "https://shop.example/checkout?token=secret",
        "click",
        "button",
        "Pay now",
        text="4111 1111 1111 1111",
        fields=("Card number", "Name"),
    )
    card = approval_presentation("browser_act", "payment", target)
    assert card.icon == "browser"
    assert card.title_key == "browser_submit_form"
    assert card.title_args.site == "shop.example"
    assert card.title_args.control == "Pay now"
    rows = {d.label: d for d in card.details}
    assert rows["Site"].value == "shop.example"
    assert rows["Button"].value == "Pay now"
    assert rows["Form fields"].value == "Card number, Name"
    assert rows["Typed text"].sensitive is True
    assert "4111" not in str(card) and "secret" not in str(card)


@pytest.mark.parametrize(
    ("tool", "target", "icon"),
    [
        ("browser_navigate", ToolTarget("https://github.com/x/y", "navigate"), "github"),
        ("browser_look", ToolTarget("https://mail.google.com/", "look"), "mail"),
        (
            "desktop_act",
            ToolTarget("", "click", "button", "Send", app_bundle_id="com.apple.mail"),
            "mail",
        ),
        (
            "desktop_act",
            ToolTarget("", "click", "switch", "Wi-Fi", app_bundle_id="com.apple.systempreferences"),
            "settings",
        ),
        ("desktop_look", ToolTarget("", "look", app_bundle_id="com.apple.finder"), "desktop"),
        ("memory_write", ToolTarget("", "memory_write", name="soul"), "memory"),
        ("memory_append", ToolTarget("", "memory_append", name="memory"), "memory"),
        ("goal_update_progress", ToolTarget("", "goal_update_progress", name="goal-1"), "goal"),
        ("goal_list", ToolTarget("", "goal_list"), "goal"),
        ("unknown_tool", ToolTarget("", "act"), "generic"),
    ],
)
def test_every_gated_tool_maps_to_a_closed_icon(tool: str, target: ToolTarget, icon: str) -> None:
    category: ApprovalCategory = "system_settings" if tool.startswith("memory") else "send"
    card = approval_presentation(tool, category, target)
    assert card.icon == icon
    assert card.title_key != "generic" or tool == "unknown_tool"
    assert card.details[-1].label == "Category"


def test_desktop_and_memory_rows_name_the_app_and_file() -> None:
    assert _rows(
        "desktop_act",
        "send",
        ToolTarget("", "press", "button", "Send", app_bundle_id="com.apple.mail", key="Return"),
    ) == {
        "App": "com.apple.mail",
        "Action": "press",
        "Control": "Send",
        "Key": "Return",
        "Category": "Send",
    }
    rows = _rows("memory_write", "system_settings", ToolTarget("", "memory_write", name="soul"))
    assert rows["File"] == "SOUL.md"


def test_stored_rows_derive_a_card_and_saved_cards_round_trip() -> None:
    legacy: JsonObject = {
        "host": "shop.example",
        "action": "click",
        "role": "button",
        "name": "Pay now",
        "text_length": 4,
        "fields": ["Card number"],
    }
    card = presentation_from_stored("browser_act", "payment", legacy)
    assert card.title_key == "browser_submit_form"
    assert (card.title_args.site, card.title_args.control) == ("shop.example", "Pay now")
    typed = next(d for d in card.details if d.label == "Typed text")
    assert typed.sensitive is True and "4 characters" in typed.value

    saved: JsonObject = {"presentation": presentation_json(card)}
    assert presentation_from_stored("browser_act", "payment", saved) == card
    malformed: JsonObject = {"presentation": {"title": 3, "details": "no"}}
    assert presentation_from_stored("browser_act", "payment", malformed).icon == "browser"

    # A presentation stored with only an engine-worded title (patch 138's
    # first shape) derives a title kind from the stored target instead.
    titled: JsonObject = {
        **legacy,
        "presentation": {
            "title": 'Allow Max to click "Pay now" on shop.example?',
            "icon": "browser",
            "details": [],
        },
    }
    derived = presentation_from_stored("browser_act", "payment", titled)
    assert derived.title_key == "browser_submit_form"
    assert "Allow Max" not in str(derived)
