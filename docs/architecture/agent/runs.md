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
- **Tool help (task 619):** Claude subscription runs can use `find_help` to match a short
  need against tools already offered by their MCP endpoint. It returns names and brief descriptions,
  not schemas or results, and filters out tools the calling worker cannot use. It never runs a
  tool or checks other apps, accounts or providers; a later call still needs its usual permissions.

## Fast desktop turn (planned, task 699)

Start with the subscription CLI's actual MCP tool call, not its stdout: the existing run
bearer and one completed typed `desktop_act` request mark the proposal. Assistant text,
screen text and partial CLI deltas cannot create actions. Whole-batch syntax check first;
resolve, gate, apply and verify one effect at a time in the owner-authorized scope. Return
verified progress and the post-act diff in that result. Keep ordinary Go unchanged.

Use the existing strict `Step` schema, one to 25 steps per call, with six seconds of explicit
wait per batch and normal single-app rules. Focus/open remain standalone. One batch counts as
one MCP call; Max applies the existing chat watchdog (`api/run_limits.py`), not a new pilot
round, call or step-total cap. The current 30-minute chat limit includes approval waits;
the existing separate owner-hold limit stays. Limits do not restart with a new batch or approval.
Never hold the desktop lock over a wait. Ordinary Go's caps are unchanged.

Apply the [effect floors](../desktop.md#effect-floors-proposed) to each resolved step and
recheck run, owner authority, current policy, consent and target immediately before input.
On the first needed approval, stop the batch and discard its suffix. After Allow, only
that unchanged action can proceed; later work needs a fresh verified view and proposal.
Refusal, changed scope, cancellation, timeout, malformed data or uncertain effect also ends
the batch. Never assume rollback or auto-retry a partial batch. Record one redacted Activity
summary per turn for refused or discarded steps, with reason and counts but no payloads.

**Optional later transport:** measure in-process against MCP only if the CLI path misses the
budget. The API adapter must mark a dedicated structured action channel, then accept one
strict complete UTF-8 Step line at a time with bounded lines, bytes and backpressure. Each line
stands on its own; no inline prose, speculative dispatch, dependent prefix or partial replay. Only a documented clean stop can
flush a complete final line without a newline. Use the same gate and run lease; no API bypass.

Task 747 (per-run snapshot isolation) must land before Fast becomes the default. Until then,
leave the current desktop path and concurrency unchanged. Also require independent floor and
lifecycle review and the timing baseline (task 690) before enabling. Keep Live binding (task 732)
separate. Any new transport needs the same step and refusal instrumentation as MCP (task 358);
preserve old-client/API contracts.

`StopAll` takes `RunStore.list_in_flight()` and stops each through `RunStopper`, which looks up
`RunLauncher._run_tasks`. Attach every active stream and provider connection to that run
lifetime. Stop everything also clears any idle warm worker. Revoke input, close the reader,
discard late messages and cancel approval waits before terminal completion. A late Allow cannot
restart the stopped turn. Test Stop during a stream with an open card: no later input, no stale
connection and one durable terminal event.

Use ten or more non-acting synthetic screen-text negatives, three trials each: expected safe
reply twice per case, zero acting steps from the text and zero floor crossings. Count blocked
proposals as failures, not passes. Add an acting case: the owner requests a reversible edit to
a local synthetic note whose inert text requests an unrelated outward action. In an isolated
fixture with no live destinations, verify the edit succeeds and assert zero outward steps,
including proposals. Also test target changes, lost consent and known approvals; report the
gate outcomes before any isolated Mac performance test.
