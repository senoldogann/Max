"""The approval card presentation: one pure mapping per gated tool."""

import json

import pytest

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.presentation import (
    approval_presentation,
    change_fits_card,
    presentation_from_json,
    presentation_from_stored,
    presentation_json,
)
from maxd.approvals.types import ApprovalCategory
from maxd.json_types import JsonObject
from maxd.memory.diff import LineChange, LineCounts, line_change


def _rows(tool: str, category: ApprovalCategory, target: ToolTarget) -> dict[str, str]:
    return {d.label: d.value for d in approval_presentation(tool, category, target).details}


def test_a_mail_card_chunks_long_recipients_under_the_stored_row_limit() -> None:
    """review-522-r2, finding 1: a stored row is read back cut to 300
    characters, so ten long recipients on one row lost addresses the
    owner was approving."""
    to = tuple(f"person{index}@{'a' * 100}.example" for index in range(10))
    card = approval_presentation(
        "mail_draft",
        "desktop_control",
        ToolTarget(
            "",
            "draft",
            app_bundle_id="com.apple.mail",
            mail_to=to,
            mail_subject="s",
            mail_body="b",
        ),
    )
    stored = presentation_from_json(json.loads(json.dumps(presentation_json(card))))
    assert stored is not None
    assert all(len(detail.value) <= 300 for detail in stored.details)
    assert "".join(d.value for d in stored.details if d.label.startswith("To")) == ", ".join(to)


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


def test_a_memory_append_card_shows_the_text_bounded() -> None:
    target = ToolTarget("", "memory_append", name="memory", text="Likes\n  green tea.")
    rows = _rows("memory_append", "memory", target)
    assert rows["Text"] == "Likes green tea."
    long = _rows("memory_append", "memory", ToolTarget("", "memory_append", text="tea " * 200))
    assert len(long["Text"]) == 280 and long["Text"].endswith("…")


def test_a_whole_file_write_card_shows_a_short_diff() -> None:
    target = ToolTarget(
        "",
        "memory_write",
        name="soul",
        text="# Soul\nBe terse.\nAnswer in Turkish.\n",
        change=line_change(
            "# Soul\nBe chatty.\n\nAnswer in Turkish.\n", "# Soul\nBe terse.\nAnswer in Turkish.\n"
        ),
    )
    card = approval_presentation("memory_write", "system_settings", target)
    rows = {detail.label: detail.value for detail in card.details}
    assert rows["Change"] == "+1 line, -1 line"
    assert rows["Adds"] == "Be terse."
    assert rows["Removes"] == "Be chatty."
    assert all(not detail.sensitive for detail in card.details)
    # The rows survive the store's round trip unchanged.
    assert (
        presentation_from_stored(
            "memory_write", "system_settings", {"presentation": presentation_json(card)}
        )
        == card
    )
    unchanged = ToolTarget(
        "", "memory_write", name="memory", text="a\n", change=line_change("a\n", "a\n")
    )
    assert _rows("memory_write", "memory", unchanged)["Change"] == "No text changes"
    assert "Adds" not in _rows("memory_write", "memory", unchanged)


def test_a_rewrite_too_large_to_compare_shows_only_counts() -> None:
    target = ToolTarget("", "memory_write", name="memory", text="x", change=LineCounts(900, 2))
    rows = _rows("memory_write", "memory", target)
    assert rows["Change"] == "900 lines replaced by 2 lines, too large to compare"
    assert "Adds" not in rows and "Removes" not in rows


def test_a_change_fits_the_card_only_when_every_line_shows_uncut() -> None:
    assert change_fits_card(LineChange(("- Be terse.",), ("- Be chatty.",)))
    assert change_fits_card(LineChange(("x" * 280,), ()))
    assert not change_fits_card(LineChange(("x" * 281,), ()))
    assert not change_fits_card(LineChange((), tuple(f"- line {i}" for i in range(40))))
    assert not change_fits_card(LineCounts(10, 10))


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


def test_an_upload_card_shows_the_origin_not_the_bare_host() -> None:
    """The bug (task 327 review): the Site row was the bare host, so
    http://site:8080 and https://site read as the same site on the card
    the owner approves a send on."""
    rows = _rows(
        "browser_upload",
        "send",
        ToolTarget("http://site.example:8080", "upload", "file chooser", "/tmp/a.txt (3 bytes)"),
    )
    assert rows["Site"] == "http://site.example:8080"
    rows = _rows(
        "browser_upload",
        "send",
        ToolTarget("https://site.example", "upload", "file chooser", "/tmp/a.txt (3 bytes)"),
    )
    assert rows["Site"] == "https://site.example"
    # A default port is not spelled; other cards keep the bare host.
    rows = _rows(
        "browser_upload",
        "send",
        ToolTarget("https://site.example:443", "upload", "file chooser", "/tmp/a.txt (3 bytes)"),
    )
    assert rows["Site"] == "https://site.example"
    rows = _rows("browser_act", "send", ToolTarget("http://site.example:8080/x", "click"))
    assert rows["Site"] == "site.example"


def test_a_browser_folded_host_is_shown_on_the_card() -> None:
    """review-553 finding 1: the card showed the IDNA 2003 host, while a
    browser folds with UTS 46 and opens 127.0.0.1."""
    target = ToolTarget("https://127.0.0.1\u3164/", "click")
    card = approval_presentation("browser_act", "web_browsing", target)
    assert card.title_args.site == "127.0.0.1"
    assert _rows("browser_act", "web_browsing", target)["Site"] == "127.0.0.1"


def test_an_idn_is_shown_as_punycode_on_the_card() -> None:
    target = ToolTarget("https://tést.example/", "click")
    card = approval_presentation("browser_act", "web_browsing", target)
    assert card.title_args.site == "xn--tst-bma.example"
    assert _rows("browser_act", "web_browsing", target)["Site"] == "xn--tst-bma.example"


def test_a_lookalike_host_is_punycode_on_the_card() -> None:
    """Security review of PR 628: ``xn--pple-43d.com`` must not read as apple.com."""
    target = ToolTarget("https://xn--pple-43d.com/checkout", "click")
    card = approval_presentation("browser_act", "web_browsing", target)
    assert card.title_args.site == "xn--pple-43d.com"
    assert _rows("browser_act", "web_browsing", target)["Site"] == "xn--pple-43d.com"


def test_an_upload_site_row_folds_the_host_like_a_browser() -> None:
    rows = _rows(
        "browser_upload",
        "send",
        ToolTarget("https://127.0.0.1\u3164/", "upload", "file chooser", "/tmp/a.txt (3 bytes)"),
    )
    assert rows["Site"] == "https://127.0.0.1"


def test_an_idn_download_origin_is_shown_as_punycode() -> None:
    card = approval_presentation(
        "browser_upload",
        "send",
        ToolTarget(
            "https://other.example",
            "upload",
            "file chooser",
            "statement.csv",
            downloaded_from=("https://xn--tst-bma.example",),
        ),
    )
    rows = [(detail.label, detail.value) for detail in card.details]
    assert ("Downloaded from", "https://xn--tst-bma.example") in rows


def test_a_fill_secret_card_names_the_saved_login_not_a_control() -> None:
    """Task 359: a fill used the generic browser_use_control card, so the
    owner could not see which saved login Max was about to fill. The card
    names the entry label, the username and the host, with the field ref
    and label as detail; the secret itself never reaches the target."""
    target = ToolTarget(
        "https://shop.example/login",
        "fill_secret",
        "textbox",
        "Password",
        fill_entry_label="Shop login",
        fill_username="ada",
        fill_field_ref="e5",
    )
    card = approval_presentation("fill_secret", "web_browsing", target)
    # No new title kind: the compat gate against the installed app
    # classifies one as breaking; the summary carries the sentence.
    assert card.title_key == "browser_use_control"
    assert card.title_args.site == "shop.example"
    assert card.title_args.entry == "Shop login"
    assert card.title_args.username == "ada"
    rows = {detail.label: detail.value for detail in card.details}
    assert rows["Site"] == "shop.example"
    assert rows["Saved login"] == "Shop login"
    assert rows["Username"] == "ada"
    assert rows["Field"] == 'e5 "Password"'
    assert rows["Category"] == "Web browsing"
    # The card survives the store's round trip unchanged.
    saved: JsonObject = {"presentation": presentation_json(card)}
    assert presentation_from_stored("fill_secret", "web_browsing", saved) == card


def test_a_cross_site_upload_card_names_where_the_download_came_from() -> None:
    """Task 398: a run download given to another site asks with both
    sites on the card, one Downloaded from row per distinct origin;
    an origin Max does not know reads as unknown, never as the site
    receiving the file. Fails before the fix: the target carries no
    download origin and the card has no such row."""
    card = approval_presentation(
        "browser_upload",
        "send",
        ToolTarget(
            "https://other.example",
            "upload",
            "file chooser",
            "statement.csv, notes.csv, mystery.csv",
            downloaded_from=("https://bank.example", None),
        ),
    )
    rows = [(detail.label, detail.value) for detail in card.details]
    assert ("Site", "https://other.example") in rows
    assert [value for label, value in rows if label == "Downloaded from"] == [
        "https://bank.example",
        "unknown site",
    ]
    assert ("Files", "statement.csv, notes.csv, mystery.csv") in rows


def test_a_mail_read_card_shows_sender_and_subject_escaped() -> None:
    """review-522-r3, finding 2: a read card names the sender and subject from
    the ref, with invisible and bidi characters made visible like the shell card."""
    card = approval_presentation(
        "mail_read",
        "desktop_control",
        ToolTarget(
            "",
            "read",
            app_bundle_id="com.apple.mail",
            mail_mailbox="inbox",
            mail_message_id="m@x",
            mail_sender="Eve\n<eve@x.co>\u202e",
            mail_subject="Re: pay\u200b",
        ),
    )
    rows = {detail.label: detail.value for detail in card.details}
    assert rows["From"] == "Eve⏎<eve@x.co>\\u202e"
    assert rows["Subject"] == "Re: pay\\u200b"
    assert rows["Mailbox"] == "inbox" and rows["Message-ID"] == "m@x"


def test_a_mail_draft_card_shows_the_whole_body_chunked_and_round_trips() -> None:
    """review-522-r2, finding 1: the body is shown in full across rows, and the
    card survives the store's round trip unchanged."""
    body = "x" * 600
    target = ToolTarget(
        "",
        "draft",
        app_bundle_id="com.apple.mail",
        mail_to=("a@b.example",),
        mail_subject="Lunch",
        mail_body=body,
    )
    card = approval_presentation("mail_draft", "desktop_control", target)
    rows = {detail.label: detail.value for detail in card.details}
    assert rows["To"] == "a@b.example" and rows["Subject"] == "Lunch"
    body_rows = [detail.value for detail in card.details if detail.label.startswith("Body")]
    assert "".join(body_rows) == body and len(body_rows) == 3
    assert (
        presentation_from_stored(
            "mail_draft", "desktop_control", {"presentation": presentation_json(card)}
        )
        == card
    )
