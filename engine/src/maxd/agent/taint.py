"""Conversation taint: which tools bring untrusted text into a conversation.

A conversation is tainted once text that someone other than the owner could
have written has entered it (docs/architecture/hands.md, task 319). Taint
lives on the conversation, not the run, because every turn replays the
history. It never clears inside a conversation.

These are pure rules; the store and the tool wrapper apply them. A tool
that reads other people's words through its own code path also calls
:func:`note_untrusted_read`, which sets the run's latch before the text
reaches the model; the wrapper stores the flag when the call returns.

The Messages tools still ask in every mode, Full Auto included, and a
Block still refuses them (task 611, review 528 r1 M1): ``messages_send``
because the chat may hold someone else's words telling Max to send, and
``messages_read`` and ``one_time_code`` because the read itself is the
owner's decision. Narrowing the reads to a tainted-chat rule is a
separate policy change.
"""

from typing import Literal

from maxd.agent.run_context import RunContext

type ToolTrust = Literal["trusted", "untrusted", "conditional"]

#: Every registered tool, classified explicitly (task 319 review): a tool
#: whose result can carry text someone other than the owner wrote is
#: untrusted, and its result taints the conversation it enters. A tool
#: with no entry here counts as untrusted, so a new tool taints until
#: someone classifies it; a test walks the real registry main.py builds
#: and fails when a registered tool has no entry.
#:
#: The run stream reads the same table, so a tainting call it reports
#: marks there too. A conditional tool is not marked by the wrapper; it
#: marks before its result returns, by its own rule (see
#: ``CONDITIONAL_TAINT``).
TOOL_TRUST: dict[str, ToolTrust] = {
    # A page, a search result or another app's window: other people's words.
    "browser_navigate": "untrusted",
    "browser_look": "untrusted",
    "browser_find": "untrusted",
    "browser_act": "untrusted",
    "browser_check": "untrusted",
    "browser_upload": "untrusted",
    "browser_screenshot": "untrusted",
    "browser_console": "untrusted",
    "browser_extract": "untrusted",
    "browser_network": "untrusted",
    # Navigation (task 615): titles, links, history entries and page text
    # come from the pages themselves.
    "browser_history": "untrusted",
    "browser_links": "untrusted",
    "browser_tabs": "untrusted",
    "browser_viewport": "untrusted",
    "browser_wait_text": "untrusted",
    # Replay returns the page it acted on; saving names the fields a
    # page asked for. Both carry the page's words, like every browser_*.
    "browser_action_save": "untrusted",
    "browser_action_run": "untrusted",
    # Extension names come from their manifests, other people's words.
    "browser_extension_load": "untrusted",
    "browser_extension_list": "untrusted",
    "browser_extension_remove": "untrusted",
    # Max's own search (task 351): titles and snippets strangers wrote.
    "web_search": "untrusted",
    # The text of any page or PDF on the web, read without a browser.
    "web_fetch": "untrusted",
    # A video's captions (task 331): the video owner's words.
    "watch_video": "untrusted",
    "desktop_look": "untrusted",
    # The matching elements of another app (task 559): their words.
    "desktop_search": "untrusted",
    # It returns the app's view after its steps, the same text as a look.
    "desktop_act": "untrusted",
    # Other people's messages and the codes they send (task 611).
    "messages_read": "untrusted",
    "one_time_code": "untrusted",
    # A send confirmation: the owner approved the text on a card.
    "messages_send": "trusted",
    # Their results may carry other people's words (an invite's title, a
    # shared reminder), as their own descriptions say.
    "calendar_events": "untrusted",
    "reminders_list": "untrusted",
    # A command's output can carry any file's text or a fetched page.
    # Polling returns the same output; a kill returns its last output.
    "shell_run": "untrusted",
    "shell_poll": "untrusted",
    "shell_kill": "untrusted",
    # The owner's own stored rows and write confirmations. A goal or
    # schedule written while tainted was approved by the owner on a card
    # showing its full text, so reading it back does not taint.
    "goal_list": "trusted",
    "goal_create": "trusted",
    "goal_update_progress": "trusted",
    "schedule_list": "trusted",
    "schedule_create": "trusted",
    "memory_write": "trusted",
    "memory_append": "trusted",
    "memory_edit": "trusted",
    "memory_recall": "conditional",
    "present_items": "trusted",
    # A page from Max's own workspace, like present_items: the result
    # names the page and its beside-files, nothing from outside.
    "present_page": "trusted",
    # The owner's own saved-login metadata, and a fill whose result is a
    # fixed outcome code: no page text and no secret value reaches the
    # model through either.
    "vault_list": "trusted",
    "fill_secret": "trusted",
    # The owner's own answer to a question the run asked; the question text
    # is the model's, derived from what the run already had.
    "ask_owner": "trusted",
    # The owner's own card outcome (saved, cancelled, expired); the value
    # never reaches the model, and the card itself is the owner's consent.
    "request_secret": "trusted",
    # A picture the run drew from its own code (task 331): the rendering
    # page is offline and reads nothing from outside, so the result is
    # the run's own work.
    "generate_image": "trusted",
}

#: The conditional tools, each with its rule and the test that pins it.
#: A registry test fails when a conditional tool is missing here or its
#: named test does not exist, so conditional cannot park a tool.
CONDITIONAL_TAINT: dict[str, tuple[str, str]] = {
    "memory_recall": (
        "marks when a hit comes from a tainted conversation",
        "test_recall_from_a_tainted_chat_taints_this_one",
    ),
}

#: What a tainted write that does not fit the approval card reads back:
#: the owner must see the whole stored text, so it is refused before
#: the gate rather than shown cut (lead decision, task 319).
TAINTED_CARD_REFUSAL = (
    "This conversation has read outside content, so the owner must be able to "
    "read the whole text on the approval card before it is saved. Nothing was "
    "saved. Keep each field to at most 280 characters of plain text on "
    "one line, with single spaces between words and nothing at either "
    "end, and no hidden or control characters (write an emoji without a "
    "variation selector), or tell the owner to ask for this in a new "
    "conversation."
)

#: Tools that ask the owner while the conversation is tainted, in every
#: approval mode: an injected page must not write itself into memory, a
#: goal or a schedule (a schedule prompt is a standing instruction).
_ASK_WHEN_TAINTED: frozenset[str] = frozenset(
    {
        "memory_append",
        "memory_edit",
        "memory_write",
        "goal_create",
        "goal_update_progress",
        "schedule_create",
    }
)


def taints_conversation(tool: str) -> bool:
    """Whether a result of ``tool`` taints the conversation it enters.

    An unknown tool counts as untrusted.
    """
    return TOOL_TRUST.get(tool, "untrusted") == "untrusted"


def asks_when_tainted(tool: str, tainted: bool) -> bool:
    """Whether ``tool`` must ask the owner because the conversation is tainted.

    An Allow or Full Auto cannot relax this below Ask; a Block still refuses.
    """
    return tainted and tool in _ASK_WHEN_TAINTED


#: The tools that bring other people's words into a chat through
#: :func:`note_untrusted_read`.
type TaintSource = Literal["messages_read", "one_time_code"]

#: The calls that ask in every mode, Full Auto included (task 611).
_ASK_ALWAYS = frozenset({"messages_read", "messages_send", "one_time_code"})


def note_untrusted_read(run: RunContext, source: TaintSource) -> None:
    """Set ``run``'s taint latch: ``source`` put untrusted text into its
    conversation. The tool wrapper stores the flag when the call returns,
    since ``source`` is untrusted in ``TOOL_TRUST``."""
    del source
    run.taint.mark()


def asks_until_taint(tool: str) -> bool:
    """Whether ``tool`` asks in every mode (task 611)."""
    return tool in _ASK_ALWAYS
