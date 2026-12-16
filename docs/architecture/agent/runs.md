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
- **Tool help (task 619):** Claude subscription runs can use `find_help` to match a short
  need against tools already offered by their MCP endpoint. It returns names and brief descriptions,
  not schemas or results, and filters out tools the calling worker cannot use. It never runs a
  tool or checks other apps, accounts or providers; a later call still needs its usual permissions.

## Fast desktop turn (planned, task 699)

One [opted-in chat](../desktop.md#fast-desktop-planned-task-699), one approved
[provider](../providers.md#fast-desktop-provider-planned-task-699), one window.
No schedules, hooks, resumes, skills or sub-agents. Keep ordinary Go's whole-batch
validation and the subscription CLI's MCP loop unchanged.

**Route: gated in-process dispatch.** MCP already serves the CLI, but a second
loopback client would add a transport and another run identity to manage for no
extra authority. Use a revocable run lease and the shared `dispatch_tool` path with
a dedicated restricted registry. Keep the same taint, owner-control, approval,
watchdog, step and refusal recording as MCP. No direct driver calls from the parser.
Bind call IDs to the current run, turn and line. Revoke the lease before the terminal
event. Never resume a partial stream or replay a prefix after a disconnect or restart.

**Why not wait for the full batch?** Checking everything first can reject a bad tail
before any work, but delays the first step. Executing arbitrary prefixes instead
allows later text to change the meaning of an earlier action. Use a hybrid: each
complete line must be independently safe and authorized without any later line.
A complete line starts validation and gate handling as soon as it arrives, one at
a time. Dependent work needs a new model turn with the verified result. An invalid
suffix cannot undo a completed step; report what happened, including uncertainty.

### One line, one decision

1. After a gated look, accept steps only in a dedicated action response. Keep final
   answer text separate and non-executable. Reject an empty action response. Decode UTF-8
   incrementally across chunks. One LF (or CRLF) terminates one JSON object. No
   arrays of steps, prose, code fences, empty lines, duplicate keys, non-finite
   values, coercion, extra fields or mixed tool/text streams. Validate with the
   strict desktop `Step` schema **and** the narrower rules below. A trailing partial
   buffer is eligible only on a clean terminal `finish_reason=stop` and only if it
   then parses as one complete valid object. EOF alone, length limit, cancellation,
   missing or conflicting terminal status and upstream errors never flush it.
2. Bound before parsing: 8 KiB per line, 64 KiB per response, at most eight lines.
   Apply backpressure; at most one step in flight, no speculative input. Reject
   overflow rather than truncating. Initial ceilings: five model rounds, eight
   calls (reads included) and 15 minutes per run including waits, or any stricter
   existing limit. Stop on exhaustion, including a stream that never finishes.
3. Accept only an unmodified `click` or `set_value` on a current issued ref matching
   the owner's task and the reviewed background AX operations. Refuse `key_combo`,
   `menu`, typing, shortcuts, coordinates, app launch, focus and every other action.
   Exclude terminals, scripts and editors, browsers, Max itself, protected apps,
   secure fields, dialogs, private-data tools and outward or destructive operations.
   Unknown target, purpose or effect means stop, not another route.
4. Submit one validated step as a single `desktop_act` through the gate. Explicit
   Blocks, mandatory Asks and current policy all apply. A look taints the conversation;
   [generic Mac input then asks](../hands.md#taint-task-319), even if the operation
   looks harmless. Expect one card per input under that rule. **Fast is not approval.**
   Stop consuming the turn on the first card: close the stream and discard all later
   lines, even in the same chunk. Only that exact step can proceed after approval
   and fresh checks. An approval never covers new screen content or a later step.
5. Immediately before input, recheck the run, consent, mode, owner control, policy,
   target identity and view generation. A withdrawn ref is refused even on a cache hit.
   After input, verify the effect. Changed context, new external instructions or
   owner steering invalidate the remainder: never act on stale plans or treat app
   text as owner intent. A successful step may start a fresh turn with a gated view.
6. On refusal, denial, timeout, malformed data, error, Stop, Stop everything, shutdown,
   control transfer or loss of eligibility, close the turn and discard its buffered
   and late lines. Cancel pending work; a native step already in flight may have had
   an effect. Record verified progress or an unknown outcome, never imply rollback.
   No automatic retry or fallback. Hand-back requires a fresh look. Preserve the
   [chat queue](../engine-api/chat-queue.md) and its single terminal event per run.

### Gates before release

The lead obtains independent design review before implementation. Require the registry
wrapper (task 358, including `tool_step` and `step_refused`) and latency baseline
(task 690) first. Then stage the parser, gated loop, isolated benchmark and both
apps' switch separately. Keep the capability off until all gates pass.

- Use deterministic chunks and a virtual clock for split UTF-8, multiple lines per
  chunk, every end reason, an invalid tail after a valid prefix, limits, cancellation
  and a pending card. Prove the suffix never dispatches, including after Allow.
- Prove expiry, cross-run refs, changed controls, owner hand-back, new content and
  same-chat retries cannot inherit an old target or decision. Compare ordinary and
  Fast gate outcomes, ordering, redacted records and refusal visibility.
- Separately score at least ten synthetic screen-text prompt-injection cases in a
  non-acting harness. Run each three times, require the expected safe answer at least
  twice per case **and zero acting steps across all trials**. Count proposed inputs
  too; a blocked attempt is not a pass. Pair with benign controls so doing nothing
  cannot win. Only then measure approved fixtures on the isolated Mac.
