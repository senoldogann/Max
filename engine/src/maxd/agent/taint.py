"""Conversation taint: which tools bring untrusted text into a conversation.

A conversation is tainted once text that someone other than the owner could
have written has entered it (docs/architecture/hands.md, task 319). Taint
lives on the conversation, not the run, because every turn replays the
history. It never clears inside a conversation.

These are pure rules; the store and the tool wrapper apply them.
"""

#: Tools outside the ``browser_`` family whose results carry untrusted text:
#: the provider's own web search (seen only in the CLI stream) and the text
#: of another app's window, which ``desktop_act`` returns after its steps
#: just as ``desktop_look`` does. Later sources (a file read outside the
#: workspace, MCP output) join here.
_UNTRUSTED_TOOLS: frozenset[str] = frozenset({"web_search", "desktop_look", "desktop_act"})

#: Tools that ask the owner while the conversation is tainted, in every
#: approval mode: an injected page must not write itself into memory.
_ASK_WHEN_TAINTED: frozenset[str] = frozenset({"memory_append", "memory_write"})


def taints_conversation(tool: str) -> bool:
    """Whether a result of ``tool`` taints the conversation it enters."""
    return tool.startswith("browser_") or tool in _UNTRUSTED_TOOLS


def asks_when_tainted(tool: str, tainted: bool) -> bool:
    """Whether ``tool`` must ask the owner because the conversation is tainted.

    An Allow or Full Auto cannot relax this below Ask; a Block still refuses.
    """
    return tainted and tool in _ASK_WHEN_TAINTED
