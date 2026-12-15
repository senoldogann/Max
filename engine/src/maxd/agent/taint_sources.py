"""Which tools bring untrusted text into a conversation: the hook for taint (task 319).

Conversation taint is not on main yet. When it lands, it marks the
conversation by wrapping the tool registry's handlers
(``ToolRegistry.wrapped``, the seam the Go run already honours) and asks
:func:`taints_conversation` which calls mark it. The list follows
``docs/architecture/hands.md`` ("Taint", Sources): every ``browser_*`` tool,
the CLI's ``web_search``, ``web_fetch``, ``desktop_look`` and
``desktop_search``, ``desktop_act``, whose result ends with the same fenced
look at the app
(task 628: the prompt now acts on it without another ``desktop_look``),
plus ``watch_video`` (task 331), whose captions are a video owner's words,
and ``mail_search`` and ``mail_read`` (task 612), whose results are other
people's mail.
``file_read`` outside the workspace and memory written under taint join
when those tools exist.
"""

#: The tools, by name, whose results are untrusted text.
TAINT_SOURCE_TOOLS: frozenset[str] = frozenset(
    {
        "web_search",
        "web_fetch",
        "watch_video",
        "desktop_look",
        "desktop_search",
        "desktop_act",
        "mail_search",
        "mail_read",
        # The owner's own Safari is a page like any other (task 634).
        "safari_open",
        "safari_read",
        "safari_act",
        "flight_search",
    }
)


def taints_conversation(tool: str) -> bool:
    """Whether a call of ``tool`` puts untrusted text into the conversation."""
    return tool.startswith("browser_") or tool in TAINT_SOURCE_TOOLS


#: Engine-posted item types whose card fields hold a stranger's words: the
#: Mail sweep's reply notice (task 612). Its message text is fixed words;
#: only the card shows the reply's sender and subject, and a card never
#: reaches the model.
UNTRUSTED_ITEM_TYPES: frozenset[str] = frozenset({"mail_reply"})
