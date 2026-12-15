# Max architecture: agent and approvals: runs and the loop

Part of [Max architecture: agent and approvals](../agent.md).

- **Runs and the loop:** with the Claude subscription, `claude -p --output-format stream-json` owns the loop and
  calls Max's tools through a loopback MCP server with Claude Code's built-in tools disabled except
  sub-agents; the approval gate runs
  inside those MCP handlers. In an interactive OpenCode Go chat maxd owns the loop for public
  read-only `web_fetch` only. It validates the whole completed batch before dispatching calls
  sequentially, using the same gate, approval broker and call lifecycle as MCP but an in-process
  run lease instead of a bearer token. Stop ends the run and its approval waits. One Go run
  has at most five model rounds, eight tool calls, and 15 minutes total (including approval
  waits). An interrupted or malformed tool batch is not replayed. Tool schemas are defined
  once in Python.
  The loopback `/mcp` endpoint accepts only the bearer issued to the current run, not a paired device token.
  Web search is Max's own `web_search` tool (task 351), served on the same endpoint as every other tool, so it
  passes the approval gate as web browsing (Block refuses it, Ask asks, a Block set mid-run refuses the next
  search) and its results go in the `web_content` fence. The backend is an adapter with one implementation,
  DuckDuckGo's lite page (no key), read through the same `WebFetcher` network rules as `web_fetch`. Before the
  tool returns results it awaits the run's `UntrustedContentHook` (`agent/tools/untrusted.py`), the one place
  conversation taint marks a search: the mark is set before the model can read the results, and a hook that
  fails withholds them. The daemon wires the conversation taint mark (`agent/tools/taint.py`), on top of the
  registry wrapper that marks every untrusted tool before its handler runs. The CLI's own
  `WebSearch`, `WebFetch` and every other built-in but `Agent` stay off: `--tools` carries only `ToolSearch` (a run with
  Max's tools, plus `Agent` for a chat, scheduled, hook or resume run) or nothing. The memory tidy run's endpoint does not serve `web_search`, and tool-free text jobs
  get no tools. Every provider gets the same base prompt (the Claude CLI's adds when to start sub-agents) and the same
  tool; Go has no browser tools, only
  `web_search` and `web_fetch` for public reads.
  A chat, scheduled, hook or resume run also gets the CLI's sub-agent tool (see [Sub-agents](sub-agents.md)).

- **A run without a model (task 691):** instant admission is decided once, in the chat queue's
  owner-chat branch, from the run's own message; the instant provider then streams the same
  `ToolCall`/`ToolResult`/text/`Done` contract with no CLI spawn and no prompt built. Owner
  steering never joins an instant run — a message sent during one starts its own run. A resolve
  failure or refusal ends the run with that message and nothing replays; the one fallback is
  an element command (task 697) that names no unique element, which reaches the model in the
  same run because no instant step has run yet. SOUL.md and MEMORY.md standing rules reach only the model.
