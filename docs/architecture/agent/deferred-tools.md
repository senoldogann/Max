# Max architecture: agent and approvals: deferred tool definitions

Part of [Max architecture: agent and approvals](../agent.md).

- **Deferred tool definitions (task 343):** Claude Code defers MCP tool definitions by default
  (tool search; only names load at session start, the model loads a definition with its built-in
  `ToolSearch` before calling), but leaving `ToolSearch` out of `--tools` loads every definition
  upfront — which is what Max's invocation did, so all 22 definitions rode in every prompt. A run
  with Max's tools now names `ToolSearch` in `--tools`/`--allowedTools` and pins
  `ENABLE_TOOL_SEARCH=true` in the child environment; the core tools (the `browser_*` and
  `memory_*` tools, `ask_owner`, `present_items`, `desktop_look`, `desktop_search`, and since task
  628 `desktop_act`, whose deferral cost every desktop run a `ToolSearch` turn) carry
  `_meta: {"anthropic/alwaysLoad": true}` in `tools/list` and load upfront, and the others
  (the goal and schedule tools, `calendar_events`, `reminders_list`, `web_fetch`) stay deferred,
  as do the three Messages tools added later (task 611) and the three Mail tools of task 612. Handlers do not change,
  so a deferred tool is callable exactly as before once its schema is loaded, and the base prompt
  tells the model to load a name-only tool's definition before its first call and never guess
  parameters. A `ToolSearch` call is an internal lookup: the stream parser drops it, so it is not
  an owner-facing step and the eval harness still scores the first real call. Measured on the
  prompt surface (`engine/tests/evals/prompt_surface/`): before, one run sent the 8,552-character
  system prompt plus 23,332 rendered characters of tool definitions (14,814 compact); after, the
  8,760-character prompt (the lookup rule adds 208) plus the 14,078 rendered characters of core
  definitions (9,123 compact) load upfront — about 9,300 rendered (5,700 compact, roughly 1,420
  tokens at four characters per token) characters no longer sent until a deferred tool is needed,
  against 133 characters of deferred tool names and the CLI's own `ToolSearch` definition,
  whose size Max does not control. The surface ceiling still counts every definition, because an
  unsupported model or `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS` falls back to loading them all
  upfront. `ask_owner` stays in the core set with `present_items`: it is the other tool that draws
  a card and must run alone, and a question is a step the owner waits on. Max's minimum CLI version is 2.1.7 for this reason: that release first enabled MCP tool
  search by default, so an older CLI would either load every definition upfront or refuse
  `ToolSearch` in `--tools`, and a refused run is worse than an actionable "update Claude Code" line.
  Evidence: the Claude Code MCP documentation ("Scale with MCP tool search", updated 2026-12-11)
  states the default deferral, the `--tools` exception, `ENABLE_TOOL_SEARCH` and the per-tool
  `anthropic/alwaysLoad` key, and the 2.1.7 changelog entry enables MCP tool search auto mode by
  default; that the owner's CLI (2.1.337) actually defers in a Max run was not verified live, and
  neither was the live eval suite (it spends the owner's subscription).
