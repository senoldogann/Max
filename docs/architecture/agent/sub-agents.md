# Max architecture: agent and approvals: sub-agents

Part of [Max architecture: agent and approvals](../agent.md).

- **Sub-agents (task 547, owner's decision):** a chat, scheduled, hook or resume run (all four share the
  chat endpoint's tool access) also gets the CLI's `Agent` tool (`Task` before the CLI renamed it) in
  `--tools` and `--allowedTools`; the memory tidy run, a skill run, Go runs and tool-free text jobs never
  do (`tests/integration/test_subagent_run_kinds.py` pins this). (Before task 351 this followed the CLI's own web search, which a
  Block on Web browsing turned off; search is now Max's gated `web_search`, so a sub-agent's search meets
  the same Block, and the Block no longer removes the tool.) It may start one type only,
  `max-worker`, defined with `--agents`: a CLI sub-agent runs on its definition's prompt, never on Max's, so
  that prompt carries Max's safety rules, joined from the same strings as Max's prompt
  (`maxd/agent/prompt_rules.py`): page and app text is data, a refusal or Block is final and never routed
  around, search through Max's `web_search` rather than a search engine in the browser, one safe shell step per command, a write checked before it is
  repeated, verified reports, no secret in chat, no quitting apps. It has no SOUL or MEMORY,
  so it may travel on argv. Every built-in type (`general-purpose`, `Explore`, `Plan`, `claude`,
  `claude-code-guide`, `fork`, `statusline-setup`) is denied with `--disallowedTools`; a call without
  `subagent_type` is `general-purpose` and is refused too. Checked on CLI 2.1.347 against a mock API: the
  worker's requests carried its prompt, every built-in type was refused, and an allow rule pinned to
  `Agent(max-worker)` was not honoured (`general-purpose` still ran), hence the deny list. The worker's
  definition also carries `disallowedTools: ["Agent"]`, so a worker cannot start a worker (found in review
  529 r2: a depth-2 worker's lines never reached the stream, so the F5 refusal failed open for its cards).
  Remote isolation is denied too: `Agent(isolation:remote)` is in `--disallowedTools`, and CLI 2.1.347
  matches it ("Permission to use Agent with isolation:remote has been denied.", checked against the
  mock). Remote isolation would launch the worker in Anthropic's cloud, always in the background, where
  it would have the CLI's own tools and could not reach Max's loopback MCP server, its run token or its
  gate; it is blocked because it would leave Max's process and read a prompt Max did not write. A
  sub-agent runs inside the same CLI process and inherits its tools: Max's MCP tools through the same
  loopback server and run token, so every
  call passes the same approval gate, and the same built-ins (verified with CLI 2.1.347: a sub-agent asked
  for Bash or Read had neither). Stopping the run kills the process, sub-agents included, and revokes the
  token, so no later call reaches a tool. `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` keeps sub-agents in the
  foreground: in the background (the CLI's default in 2.1.347) the main agent ends its turn at once and the
  stream carries a `result` before the sub-agent is done, which would end the run and kill it. The parser
  reads every line that carries `parent_tool_use_id`: agents are numbered by start order (0 is the main
  agent) with a `depth` (the starter's plus one); a sub-agent's tool calls become `tool_call` events with
  additive `agent` and `depth` fields (absent for the main agent), a call to a tool Max never offered (a
  `Bash` the CLI refused, or a worker's own `Agent` call, so no phantom sub-agent is counted) is dropped, like `ToolSearch`, and an activity row skips any stored name with no
  kind, its text never enters the reply, and a
  start is a `subagent` tool call with a `subagent_start` step built from the stream (outcome `unknown`, no
  duration, never the instructions), recorded under the agent that started it. The parser records each
  sub-agent's `subagent_type` from the starting `Agent` call's input or its first line, lower-cased, so
  Max's own layer fails closed whatever type the CLI adds later. The MCP server reads the
  call's `tool_use` id from `_meta` (`claudecode/toolUseId`), and the run's ledger maps it to the agent the
  stream named and the type it recorded, so the call's `tool_step` and its `approval_ask` step carry that
  agent. A call whose provider id is not yet named waits for the stream reader, which commits every
  earlier event first and can lag seconds behind a busy database: it runs once named, and is refused
  when the stream ends without naming it or after a 30 s cap (found in review 529 r3). So is every Max
  tool call from an agent whose type is not `max-worker`: a call with no provider id stays on the main agent only in a run
  that starts no sub-agents; in one that does, it is refused like an unnamed one, so a CLI that stopped
  sending the id fails closed (found in review 529 r4). The main agent's calls the stream always names
  (found in review 529 r2). A sub-agent cannot show cards,
  ask the owner or request a secret: `present_items`, `present_page`, `ask_owner` and `request_secret`
  refuse a call the stream names as a sub-agent's, so nothing reaches the owner without the main agent's
  review. Nor can a worker attach a generated image: only Max may call `generate_image` (task 638).
  It cannot change memory either: `memory_edit`, `memory_append` and `memory_write` (the SOUL.md
  writer) are refused for every sub-agent, and its report is the only way a finding reaches Max (found in
  review 529 r2); so the rule on what memory may hold is in Max's prompt only. Nor can it set work for later
  runs: `schedule_create`, `goal_create`, `goal_update_progress` and `browser_action_save` are refused for
  every sub-agent, because a schedule's prompt later runs as the main agent and the others are stored for
  later runs (lead decision, review 529 r3; the last two from review 529 r4). `browser_extension_load`
  and `browser_extension_remove` stay open to a worker: loading asks the owner twice. Each of these refusals, and an untraced or
  foreign-type call's, records as a refused step: a `denied`/`hard_denied` `tool_step` and one
  `step_refused` event per distinct refusal in the run (task 387), as the gate's refusals do; dispatch and
  the registry wrapper share the run's key set, so a key records once whichever refused it. Owner steering reaches only the main agent's calls: a sub-agent's call, or one with an
  unnamed id, leaves it queued for the main agent's next call (found in review 529 r3). A
  denied approval ends that call only, as in the main agent. Usage counts every agent: each sub-agent
  reports one `usage` event with its `agent` when
  it hands back (its messages once by id, plus the hand-back report's usage, which the CLI writes only into
  the `Agent` tool result); these are estimates, since a sub-agent's `assistant` lines carry partial output
  counts. The final `usage` without `agent` is the run's total, sub-agents included: for a run that started
  one, the result line's `modelUsage` summed over its models, which the CLI counts exactly. Activity rows carry an
  additive `subagents` count; a start is no action of its own, the sub-agent's tools are. The prompt asks
  for sub-agents only for long independent parts, at most three at once, and only as `max-worker`.
