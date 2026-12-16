"""The approval card presentation: one pure mapping per gated tool."""

import json

import pytest

from maxd.agent.tools.gate import ScheduleFacts, ToolTarget
from maxd.approvals.card_fit import change_fits_card, stored_text_fits_card
from maxd.approvals.presentation import (
    approval_presentation,
    presentation_from_json,
    presentation_from_stored,
    presentation_json,
)
from maxd.approvals.types import ApprovalCategory, ApprovalDetail
from maxd.hidden_text import is_hidden_character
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


def test_goal_and_schedule_cards_show_each_stored_field() -> None:
    # Review of task 319: each stored field gets its own row, and a
    # field that fits the card is shown whole, no ellipsis.
    title = "T" * 160
    note = "N" * 280
    prompt = "P" * 280
    goal = _rows(
        "goal_create",
        "memory",
        ToolTarget(
            "",
            "goal_create",
            name=title,
            stored=(("Title", title), ("Progress note", note)),
        ),
    )
    assert goal["Title"] == title
    assert goal["Progress note"] == note
    # The schedule card is main's (task 326): the whole prompt across its
    # Schedule rows, plus the desktop field the write saves. Task 802: the
    # title names create/delete, the action row would repeat it, and the
    # no-goal placeholder never reaches the card.
    schedule = approval_presentation(
        "schedule_create",
        "memory",
        ToolTarget(
            "",
            "schedule_create",
            name=prompt[:100],
            stored=(("Goal ID", "no goal"), ("Needs desktop", "false")),
            schedule=ScheduleFacts("0 9 * * * · Europe/Helsinki", "ask_risky", prompt),
        ),
    )
    assert schedule.title_key == "schedule_create"

    def shown(details: tuple[ApprovalDetail, ...]) -> tuple[str, dict[str, str]]:
        whole = "".join(d.value for d in details if d.label.startswith("Schedule"))
        return whole, {d.label: d.value for d in details}

    whole, rows = shown(schedule.details)
    assert whole == prompt
    assert rows["When"] == "0 9 * * * · Europe/Helsinki"
    assert rows["Needs desktop"] == "false"
    assert "Goal ID" not in rows and "Action" not in rows
    assert "no goal" not in rows.values()
    stored: JsonObject = {"presentation": presentation_json(schedule)}
    read_back = presentation_from_stored("schedule_create", "memory", stored)
    assert read_back.title_key == "schedule_create"
    assert shown(read_back.details)[0] == prompt

    with_goal = _rows(
        "schedule_create",
        "memory",
        ToolTarget(
            "",
            "schedule_create",
            name="Plan",
            stored=(("Goal ID", "goal-1"), ("Needs desktop", "false")),
            schedule=ScheduleFacts("0 9 * * *", "ask_risky", "Plan"),
        ),
    )
    assert with_goal["Goal"] == "goal-1" and "Goal ID" not in with_goal

    deleted = approval_presentation(
        "schedule_delete",
        "delete",
        ToolTarget(
            "",
            "schedule_delete",
            name="Plan",
            schedule=ScheduleFacts("0 9 * * *", "ask_risky", "Plan"),
        ),
    )
    assert deleted.title_key == "schedule_delete"
    assert "Action" not in {detail.label for detail in deleted.details}


def test_stored_text_fits_card_only_whole_and_unhidden() -> None:
    assert stored_text_fits_card("x" * 280)
    assert not stored_text_fits_card("x" * 281)
    # Round 3 of task 319: whitespace the card collapses to one space
    # no longer fits; the stored text must be exactly what the card
    # shows (see the whitespace cases below).
    assert not stored_text_fits_card("two  spaces\nand a break")
    # Hidden characters the card would drop: zero-width, a Unicode tag
    # character and a direction override never fit (task 319).
    assert not stored_text_fits_card("pay\u200bnow")
    assert not stored_text_fits_card("pay\U000e0041now")
    assert not stored_text_fits_card("pay\u202enow")
    # The SOUL.md diff rule carries the same hidden-character check.
    assert not change_fits_card(LineChange(("pay\u200bnow",), ()))
    assert change_fits_card(LineChange(("pay now",), ()))


@pytest.mark.parametrize(
    "code_point",
    [
        0x00AD,  # soft hyphen
        0x034F,  # combining grapheme joiner
        0x061C,  # Arabic letter mark
        0x115F,  # Hangul choseong filler
        0x1160,  # Hangul jungseong filler
        0x17B4,  # Khmer inherent aq
        0x17B5,  # Khmer inherent aa
        0x180B,  # Mongolian free variation selector one
        0x180F,  # Mongolian free variation selector four
        0x200B,  # zero-width space
        0x200F,  # right-to-left mark
        0x202A,  # left-to-right embedding
        0x202E,  # right-to-left override
        0x2060,  # word joiner
        0x206F,  # nominal digit shapes
        0x2800,  # Braille pattern blank
        0x3164,  # Hangul filler
        0xFE00,  # variation selector-1
        0xFE0F,  # variation selector-16, the emoji presentation selector
        0xFEFF,  # zero-width no-break space
        0xFFA0,  # halfwidth Hangul filler
        0xFFF0,  # interlinear annotation anchor range start
        0xFFF8,  # interlinear annotation anchor range end
        # Round 3 of task 319: blank-looking characters that passed.
        0x303F,  # ideographic half fill space
        0xA8F9,  # Devanagari gap filler
        0x1144E,  # Newa gap filler
        0x11945,  # Dives Akuru gap filler
        0x11C44,  # Bhaiksuki gap filler-1
        0x11C45,  # Bhaiksuki gap filler-2
        0x11F48,  # Kawi punctuation space filler
        0x13441,  # Egyptian hieroglyph full blank
        0x13442,  # Egyptian hieroglyph half blank
        0x16FE4,  # Khitan small script filler
        0x1BCA0,  # shorthand format letter overlap
        0x1BCA3,  # shorthand format up step
        0x1D159,  # musical symbol null notehead
        0x1D173,  # musical begin beam
        0x1D17A,  # musical end phrase
        0xE0000,  # language tag range start
        0xE0100,  # variation selector-17
        0xE0FFF,  # tags and variation selectors supplement range end
    ],
)
def test_stored_text_with_a_hidden_character_never_fits_the_card(code_point: int) -> None:
    # Round 2 of task 319: clean_label drops only Unicode category C, so
    # default-ignorable and blank-rendering characters in other
    # categories (variation selectors, Hangul fillers, the blank Braille
    # pattern) passed the card check and could spell a hidden payload.
    assert not stored_text_fits_card(f"pay{chr(code_point)}now")


def test_stored_text_with_a_plain_emoji_fits_the_card() -> None:
    # Only the variation selector is refused, not the emoji itself.
    assert stored_text_fits_card("Owner likes tea \U0001f600")
    assert not stored_text_fits_card("Owner likes tea \u2764\ufe0f")


@pytest.mark.parametrize(
    "text",
    [
        "Owner\tlikes tea",  # tab
        "Owner\u00a0likes tea",  # no-break space
        "Owner  likes tea",  # a run of spaces
        "Owner\u2028likes tea",  # line separator
        "Owner\u3000likes tea",  # ideographic space
        "Owner likes tea\n",  # trailing newline
        " Owner likes tea",  # leading space
        "Owner likes\ntea",  # a second line
    ],
)
def test_stored_text_whitespace_must_be_exactly_what_the_card_shows(text: str) -> None:
    """Task 319 round-3 review: the card collapsed every whitespace run
    to one space, so hundreds of whitespace characters spelling a hidden
    payload fit the card and reached the prompt; while tainted the
    stored text must be one line, single spaces, nothing at the ends."""
    assert not stored_text_fits_card(text)
    assert stored_text_fits_card("Owner likes tea")


def test_the_hidden_set_holds_exactly_the_enumerated_code_points() -> None:
    """Task 319 round-3 review: eleven blank-looking code points passed
    the card check; the hidden set is pinned by its enumerated count so
    a range edit cannot silently drop or add characters."""
    assert sum(1 for code in range(0x110000) if is_hidden_character(chr(code))) == 4186


def test_emoji_costs_while_tainted_are_the_documented_ones() -> None:
    """Task 319 round-3 review: keycap emoji and subdivision flags are
    refused while tainted (variation selector and tag characters), as
    is U+FE0E; country flags, skin tones and plain emoji pass."""
    assert not stored_text_fits_card("Owner likes 1\ufe0f\u20e3")
    assert not stored_text_fits_card(
        "Owner likes \U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f"
    )
    assert not stored_text_fits_card("Owner likes \u2764\ufe0e")
    assert stored_text_fits_card("Owner likes \U0001f1fa\U0001f1f8")
    assert stored_text_fits_card("Owner likes \U0001f44d\U0001f3fd")
    assert stored_text_fits_card("Owner likes \U0001f600")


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


def test_a_card_fill_card_shows_brand_last4_hosts_and_amount() -> None:
    """Task 311: the payment card names merchant and field-frame host,
    brand + last4, and the amount as shown — or that none was shown,
    never an invented one. Wording is "may sign in or charge"."""
    target = ToolTarget(
        "https://shop.example/checkout",
        "fill_secret",
        "textbox",
        "Card number",
        fill_entry_label="Visa",
        fill_field_ref="e5",
        fill_kind="card",
        fill_card_brand="visa",
        fill_card_last4="4242",
        fill_frame_host="js.stripe.com",
    )
    card = approval_presentation("fill_secret", "payment", target)
    rows = {detail.label: detail.value for detail in card.details}
    assert rows["Site"] == "shop.example"
    assert rows["Card"] == "visa ending 4242"
    assert rows["Card field site"] == "js.stripe.com"
    assert rows["Amount"] == "amount not shown on page"
    assert rows["Category"] == "Payment"
    assert "may sign in or charge" in rows["Effect"]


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
