"""Messaging pages and apps send on Return; terminals and script apps run code."""

import pytest

from maxd.agent.gate import RiskCategory, classify
from support.gate_cases import Case, app_return, enter, typed

_SEND = RiskCategory.SEND
_RUN = RiskCategory.SYSTEM_SETTINGS
_NONE = RiskCategory.NONE
_TERMINAL = "com.apple.Terminal"
_ITERM = "com.googlecode.iterm2"
_SCRIPT_EDITOR = "com.apple.ScriptEditor2"
_SHORTCUTS = "com.apple.shortcuts"
_MESSAGES = "com.apple.MobileSMS"
_SLACK = "com.tinyspeck.slackmacgap"
_NOTES = "com.apple.Notes"

RISKY: list[Case] = [
    # Messaging hosts match by domain suffix and by messaging section.
    enter("messenger-bare", "", "https://messenger.com/t/1", _SEND),
    enter("messenger-www", "", "https://www.messenger.com/t/1", _SEND),
    enter("linkedin-messaging", "", "https://www.linkedin.com/messaging/thread/1/", _SEND),
    enter("x-messages", "", "https://x.com/messages/1-2", _SEND),
    enter("twitter-messages", "", "https://twitter.com/messages/1-2", _SEND),
    enter("slack-app", "", "https://app.slack.com/client/T1/C1", _SEND),
    enter("slack-workspace", "", "https://myteam.slack.com/archives/C1", _SEND),
    enter("google-chat", "", "https://chat.google.com/room/1", _SEND),
    # The box's own name does not hide a messaging page.
    enter("x-reply-box", "Search Direct Messages", "https://x.com/messages/1-2", _SEND),
    # Desktop messaging apps.
    app_return("signal", "org.whispersystems.signal-desktop", _SEND),
    app_return("discord", "com.hnc.Discord", _SEND),
    app_return("teams", "com.microsoft.teams2", _SEND),
    app_return("outlook", "com.microsoft.Outlook", _SEND),
    app_return("messenger-app", "com.facebook.archon", _SEND),
    # Return in a terminal runs the command line.
    app_return("terminal-return", _TERMINAL, _RUN),
    app_return("iterm-return", _ITERM, _RUN),
    Case("terminal-submit", "", _RUN, role="textbox", action="press_enter", bundle_id=_TERMINAL),
    # Run or Cmd+R in a script app runs the script or shortcut.
    Case("script-editor-run", "Run", _RUN, bundle_id=_SCRIPT_EDITOR),
    Case(
        "script-editor-cmd-r",
        "",
        _RUN,
        role="AXTextArea",
        action="press",
        bundle_id=_SCRIPT_EDITOR,
        key="cmd+r",
    ),
    Case("shortcuts-run", "Run", _RUN, bundle_id=_SHORTCUTS),
    Case("shortcuts-run-menu", "Run Shortcut", _RUN, role="AXMenuItem", bundle_id=_SHORTCUTS),
    Case("automator-run", "Run", _RUN, bundle_id="com.apple.Automator"),
    # A typed newline commits where Return does.
    typed("terminal-typed-newline", "ls\n", _RUN, _TERMINAL),
    typed("iterm-typed-crlf", "ls\r\n", _RUN, _ITERM),
    typed("messages-typed-newline", "hi\n", _SEND, _MESSAGES),
    typed("slack-typed-cr", "hi\r", _SEND, _SLACK),
    typed("whatsapp-web-typed-newline", "hi\n", _SEND, url="https://web.whatsapp.com/"),
    typed("messenger-typed-newline", "hi\n", _SEND, url="https://messenger.com/t/1"),
]

STAY_NONE: list[Case] = [
    enter("messenger-lookalike", "", "https://evilmessenger.com/t/1", _NONE),
    enter("slack-lookalike", "", "https://notslack.com/archives/C1", _NONE),
    enter("linkedin-feed", "", "https://www.linkedin.com/feed/", _NONE),
    enter("x-home", "", "https://x.com/home", _NONE),
    # Return in a script app edits or searches; it does not run.
    app_return("script-editor-return", _SCRIPT_EDITOR, _NONE),
    Case(
        "shortcuts-search-return",
        "Search",
        _NONE,
        role="AXSearchField",
        action="press",
        bundle_id=_SHORTCUTS,
        key="return",
    ),
    # Run words count only on buttons and menu items.
    Case("terminal-tab-npm-run", "npm run dev", _NONE, role="AXTab", bundle_id=_TERMINAL),
    Case("terminal-text-run", "Run", _NONE, role="AXStaticText", bundle_id=_TERMINAL),
    Case(
        "script-editor-cmd-r-terminal",
        "",
        _NONE,
        role="AXTextArea",
        action="press",
        bundle_id=_TERMINAL,
        key="cmd+r",
    ),
    Case("terminal-type", "", _NONE, role="AXTextArea", action="type", bundle_id=_TERMINAL),
    # A typed newline elsewhere, or no newline at all, is just text.
    typed("notes-typed-newline", "a\nb", _NONE, _NOTES),
    typed("script-editor-typed-newline", "run\n", _NONE, _SCRIPT_EDITOR),
    typed("terminal-typed-no-newline", "ls", _NONE, _TERMINAL),
    typed("messages-typed-no-newline", "hi", _NONE, _MESSAGES),
    typed("docs-typed-newline", "a\nb", _NONE, url="https://docs.example/editor"),
    Case(
        "terminal-tab-key",
        "",
        _NONE,
        role="AXTextArea",
        action="press",
        bundle_id=_TERMINAL,
        key="tab",
    ),
]


@pytest.mark.parametrize("case", [*RISKY, *STAY_NONE], ids=lambda case: case.probe)
def test_classify_apps_and_messaging_pages(case: Case) -> None:
    verdict = classify(case.target())

    assert verdict.category is case.expected
    assert verdict.risky is (case.expected is not RiskCategory.NONE)
