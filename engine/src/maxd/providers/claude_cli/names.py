"""Names the claude-subscription provider's command half and stream half both use.

They live in their own leaf module so that neither ``parse`` nor ``command`` has to import
the other: ``parse`` re-exports ``command``'s public names for callers that still import
them from here.
"""

MCP_TOKEN_ENV = "MAX_LOCAL_MCP_TOKEN"
MCP_WAIT_MS = 720_000


#: The CLI's own lookup for deferred MCP tool definitions (task 343). Tool search
#: is on by default in Claude Code, but leaving ``ToolSearch`` out of ``--tools``
#: loads every MCP definition upfront instead, so a run with Max's tools names
#: it explicitly. It is an internal lookup, never an owner-facing step: the
#: parser drops its calls instead of emitting them as run events.
TOOL_SEARCH_TOOL = "ToolSearch"

#: The CLI's sub-agent tool (task 547), ``Task`` before the CLI renamed it. A chat,
#: scheduled, hook or resume run with Max's tools may start sub-agents; they run inside the same CLI
#: process, inherit ``--tools`` and ``--allowedTools`` (so they reach only Max's MCP tools
#: and ``ToolSearch``), call Max through the same MCP server and run token, and die with
#: the process when the run stops. The memory tidy run and a tool-free text job never get it.
SUBAGENT_TOOL = "Agent"

#: The CLI's own web tools, denied outright (review-525-r1). ``--tools`` already
#: leaves them out; the deny list keeps them out should a later CLI stop treating
#: ``--tools`` as exhaustive, since a search must go through Max's ``web_search``.
#: ``Agent`` stays off this list: sub-agents run through it.
DISALLOWED_BUILT_INS = ("WebSearch", "WebFetch")
