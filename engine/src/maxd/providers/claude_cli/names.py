"""Names the claude-subscription provider's command half and stream half both use.

They live in their own leaf module so that neither ``parse`` nor ``command`` has to import
the other: ``parse`` re-exports ``command``'s public names for callers that still import
them from here.
"""

MCP_TOKEN_ENV = "MAX_LOCAL_MCP_TOKEN"
MCP_WAIT_MS = 720_000


#: The one built-in tool Max lets the CLI use on the owner's behalf: its own web
#: search. Physical browsing (opening pages, clicking, signing in) stays on Max's
#: browser tools.
WEB_SEARCH_TOOL = "WebSearch"

#: The CLI's own lookup for deferred MCP tool definitions (task 343). Tool search
#: is on by default in Claude Code, but leaving ``ToolSearch`` out of ``--tools``
#: loads every MCP definition upfront instead, so a run with Max's tools names
#: it explicitly. It is an internal lookup, never an owner-facing step: the
#: parser drops its calls instead of emitting them as run events.
TOOL_SEARCH_TOOL = "ToolSearch"

#: The CLI's sub-agent tool (task 547), ``Task`` before the CLI renamed it. A run whose
#: tool access allows web search may start sub-agents; they run inside the same CLI
#: process, inherit ``--tools`` and ``--allowedTools`` (so they reach only Max's MCP tools
#: and the same built-ins), call Max through the same MCP server and run token, and die
#: with the process when the run stops. A tool-free text job never gets it.
SUBAGENT_TOOL = "Agent"
