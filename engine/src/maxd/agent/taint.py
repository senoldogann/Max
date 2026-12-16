"""Conversation taint: which tools bring untrusted text into a conversation.

A conversation is tainted once text that someone other than the owner could
have written has entered it (docs/architecture/hands.md, task 319). Taint
lives on the conversation, not the run, because every turn replays the
history. It never clears inside a conversation.

These are pure rules; the store and the tool wrapper apply them.

The Messages tools (task 611) report through :func:`note_untrusted_read`,
the seam main added before taint landed, and still ask in every mode
(:func:`asks_until_taint`): main made every Messages call ask while taint
was unknown, and narrowing that to a tainted-chat rule is a policy change
for the lead, not part of landing the mark. A Block still refuses them.

The Mail tools (task 612) work the same way: ``mail_search`` and ``mail_read``
bring other people's mail in and report through :func:`note_untrusted_read`;
``mail_draft`` only saves a draft. All three ask in every mode until taint
narrows them, so a page read earlier in the chat cannot have Max search,
read or draft mail with no card (review-522-r1).
"""

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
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
    # It fills and submits a sign-up form on the page (task 418): the page's
    # own text comes back like any browser act.
    "browser_create_login": "untrusted",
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
    # Kiwi.com's quotes, baggage lines and links (task 616): a travel
    # site's own words, marked by the tool itself like web_search.
    "flight_search": "untrusted",
    # The text of any page or PDF on the web, read without a browser.
    "web_fetch": "untrusted",
    # A video's captions (task 331): the video owner's words.
    "watch_video": "untrusted",
    "desktop_look": "untrusted",
    "desktop_clipboard_read": "untrusted",
    "desktop_clipboard_write": "trusted",
    # It returns the app's view after its steps, the same text as a look.
    "desktop_act": "untrusted",
    # Element names from the app's own view, like a look (task 354).
    "desktop_search": "untrusted",
    # Only Max's own fixed sentence comes back (task 692): the pointer
    # moves to a ref from an earlier look, which already marked the chat.
    "desktop_point": "trusted",
    # The owner's own Safari is a page like any other (task 634).
    "safari_open": "untrusted",
    "safari_read": "untrusted",
    "safari_act": "untrusted",
    # Running apps' names (task 518): whoever made an app chose its name,
    # and the result is fenced as untrusted desktop text.
    "desktop_apps": "untrusted",
    # Their results may carry other people's words (an invite's title, a
    # shared reminder), as their own descriptions say.
    "calendar_events": "untrusted",
    "reminders_list": "untrusted",
    # A write reads back what the run itself asked EventKit to save and the
    # name of the owner's own calendar or list; no one else's text returns.
    # A write asking in a tainted chat is the gate's rule (``CALENDAR_WRITES``
    # in ``gate_categories``), not a trust question.
    "calendar_create_event": "trusted",
    "reminders_create": "trusted",
    # Other people's messages, and a code someone sent (task 611):
    # both report through note_untrusted_read as well.
    "messages_read": "untrusted",
    "one_time_code": "untrusted",
    # Other people's mail (task 612): search results and a mail's text.
    "mail_search": "untrusted",
    "mail_read": "untrusted",
    # Imported Chrome history (task 679): page titles and addresses are
    # the pages' own words, like a browser read.
    "history_search": "untrusted",
    # It only saves a draft for the owner to send; the result is a fixed
    # confirmation. Like messages_send it asks in every mode.
    "mail_draft": "trusted",
    # Another app's text comes back (task 324); it marks by its own
    # rule, after its gate, so the gate reads the taint already there.
    "apple_script": "conditional",
    # A command's output can carry any file's text or a fetched page.
    # Polling returns the same output; a kill returns its last output.
    "shell_run": "untrusted",
    "shell_poll": "untrusted",
    "shell_kill": "untrusted",
    # Contact names and addresses may come from a shared address book.
    "contacts_lookup": "untrusted",
    # The owner's own stored rows and write confirmations. A goal or
    # schedule written while tainted was approved by the owner on a card
    # showing its full text, so reading it back does not taint.
    "goal_list": "trusted",
    "goal_create": "trusted",
    "goal_update_progress": "trusted",
    "schedule_list": "trusted",
    "schedule_create": "trusted",
    # A confirmation that the owner's own schedule is gone, approved on
    # its card (task 326): no outside text.
    "schedule_delete": "trusted",
    "memory_write": "trusted",
    "memory_append": "trusted",
    "memory_edit": "trusted",
    "memory_recall": "conditional",
    "present_items": "trusted",
    # A page from Max's own workspace, like present_items: the result
    # names the page and its beside-files, nothing from outside.
    "present_page": "trusted",
    # Task 619: returns only names and descriptions of Max's own registered
    # tools, matched against the owner's need; no outside text reaches it.
    "find_help": "trusted",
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
    # The owner finishing a login, CAPTCHA or payment step (task 249); the
    # result is a fixed sentence, and no page text reaches the model.
    "request_owner_help": "trusted",
    # A fixed confirmation naming the recipient the run itself gave
    # (task 611); no message text comes back. Sending still asks in
    # every mode (asks_until_taint), because the chat may already
    # hold someone else's words telling Max to send.
    "messages_send": "trusted",
    # It only saves a draft for the owner to send; the result is a fixed
    # confirmation. Like messages_send it asks in every mode.
    "message_draft": "trusted",
    # A picture the run drew from its own code (task 331): the rendering
    # page is offline and reads nothing from outside, so the result is
    # the run's own work.
    "generate_image": "trusted",
    # A file's text may hold anyone's words (a download, a mail
    # attachment), workspace files included: reading one taints (task 322).
    "file_read": "untrusted",
    # A listing outside the Max workspace names other people's files;
    # a workspace listing is Max's own work unless it names a marked file.
    "file_list": "conditional",
    # An edit's result ("not found", ambiguous line numbers) and an undo's
    # tell whether a text is in a file, so outside the workspace, or on a
    # file a tainted chat wrote, they taint like a read.
    "file_edit": "conditional",
    "file_undo": "conditional",
    # An office edit's result tells whether a text or sheet is in the file,
    # so it taints like an edit (task 865).
    "office_file": "conditional",
    # Return paths and counts only, never a file's text.
    "file_write": "trusted",
    "file_trash": "trusted",
}

#: The conditional tools, each with its rule and the test that pins it.
#: A registry test fails when a conditional tool is missing here or its
#: named test does not exist, so conditional cannot park a tool.
CONDITIONAL_TAINT: dict[str, tuple[str, str]] = {
    "apple_script": (
        "marks after the gate allows and before osascript starts",
        "test_apple_script_marks_taint_after_the_gate_before_it_runs",
    ),
    "memory_recall": (
        "marks when a hit comes from a tainted conversation",
        "test_recall_from_a_tainted_chat_taints_this_one",
    ),
    "file_list": (
        "marks when the folder is outside the Max workspace, or lists a marked file",
        "test_a_list_outside_the_workspace_taints",
    ),
    "file_edit": (
        "marks when the file is outside the Max workspace, or a tainted chat wrote it",
        "test_an_edit_or_undo_outside_the_workspace_taints",
    ),
    "file_undo": (
        "marks when the file is outside the Max workspace, or a tainted chat wrote it",
        "test_an_edit_or_undo_outside_the_workspace_taints",
    ),
    "office_file": (
        "marks when the file is outside the Max workspace, or a tainted chat wrote it",
        "test_an_office_edit_outside_the_workspace_taints",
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
#: goal or a schedule (a schedule prompt is a standing instruction), and
#: it must not carry data out in a ``web_fetch`` address, whose path and
#: query the called server reads whole (task 358; the gate classifies a
#: tainted fetch as a send). For ``web_fetch`` the taint that counts is
#: the one from before the call: the fetch's own mark, landed before its
#: handler runs, must not make a clean conversation's first fetch ask.
#: Generic desktop input can change state even when its label does not
#: describe the effect. Ask for the input without interpreting app UI.
_ASK_WHEN_TAINTED: frozenset[str] = frozenset(
    {
        "desktop_clipboard_write",
        "memory_append",
        "memory_edit",
        "memory_write",
        "goal_create",
        "goal_update_progress",
        "schedule_create",
        "web_fetch",
        "desktop_act",
        "browser_extension_remove",
    }
)


def taints_conversation(tool: str) -> bool:
    """Whether a result of ``tool`` taints the conversation it enters.

    An unknown tool counts as untrusted.
    """
    return TOOL_TRUST.get(tool, "untrusted") == "untrusted"


def effective_taint(run: "RunContext", tool: str) -> bool:
    """The taint the gate judges ``tool`` by.

    ``web_fetch`` is judged by the taint from before its own call: the
    wrapper marks before the handler runs, and that mark must not make
    a clean conversation's first fetch a send (task 358). Outside a
    wrapped call there is no snapshot and the latch decides, as it does
    for every other tool.
    """
    if tool == "web_fetch":
        before = run.taint.tainted_before_call()
        if before is not None:
            return before
    return run.taint.is_set()


def asks_when_tainted(tool: str, tainted: bool) -> bool:
    """Whether ``tool`` must ask the owner because the conversation is tainted.

    An Allow or Full Auto cannot relax this below Ask; a Block still refuses.
    """
    return tainted and tool in _ASK_WHEN_TAINTED


#: The tools that bring other people's words into a chat through the
#: seam main added before taint landed (task 611).
type TaintSource = Literal[
    "messages_read", "one_time_code", "mail_search", "mail_read", "history_search"
]

#: The Messages calls that ask in every mode (task 611, review 528 r1
#: M1): on main every chat counted as tainted while taint was unknown.
#: Taint landing keeps the rule as main shipped it; narrowing the reads
#: to a tainted-chat rule is the lead's call.
_ASK_UNTIL_TAINT = frozenset(
    {
        "messages_read",
        "messages_send",
        "message_draft",
        "one_time_code",
        "mail_search",
        "mail_read",
        "mail_draft",
    }
)


def note_untrusted_read(run: "RunContext", source: TaintSource) -> None:
    """Record that ``source`` put untrusted text into ``run``'s conversation.

    Sets the run's latch, so the gate reads this run as tainted from
    here on. The registry wrapper (``maxd.agent.tools.taint``) marks
    and stores the flag before a tainting handler runs, so on that
    path this only re-sets a latch that is already set; it is the
    mark for any path that reaches the tool unwrapped.
    """
    del source
    run.taint.mark()


def asks_until_taint(tool: str) -> bool:
    """Whether ``tool`` asks in every mode, tainted chat or not."""
    return tool in _ASK_UNTIL_TAINT


#: Engine-posted item types whose card fields hold a stranger's words: the
#: Mail sweep's reply notice (task 612). Its message text is fixed words;
#: only the card shows the reply's sender and subject, and a card never
#: reaches the model.
UNTRUSTED_ITEM_TYPES: frozenset[str] = frozenset({"mail_reply"})
