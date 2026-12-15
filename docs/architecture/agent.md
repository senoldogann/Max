# Max architecture: agent and approvals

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
  A chat, scheduled, hook or resume run also gets the CLI's sub-agent tool (see Sub-agents below).
- **Tool steps (task 548):** every tool call a run makes is persisted as a `tool_step` run event: a closed
  `kind` (no catch-all; a tool with no kind fails the unit test that walks the registry), the tool, a target
  only where an allowlisted extractor can name one without content (a site's host with port and userinfo
  stripped and punycoded, never an IP literal or a local-network name; an app's name; a file's name without
  its folder), a closed outcome and reason, counts the arguments carry, and timing. Typed values, queries
  and page text never enter a step; `browser_act`, `desktop_act` and memory queries name no target. Cards
  (the secret card included) and a question are part of the answer and record no step. An approval wait is its own `approval_ask`
  step with the decision as its outcome, recorded before the call it gated. `web_search` records its step
  like any other tool, never its query. A sub-agent start never reaches the MCP server, so its step is
  built from the stream's tool call with outcome `unknown` and no duration (see Sub-agents). Steps ride the run-event stream like every other event: an older app skips the unknown
  type, and `kind`, `outcome` and `reason` are listed in `open-response-fields.json` with MaxKit decode
  proofs, so their sets can grow once a `stable-*` tag carries the list. API stays 3.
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
- **Activity runs (task 539):** the activity tab lists one row per run, not chats. When a run ends, its
  title (the prompt's first line), one-line outcome and narrative (from the model's reply, or the error)
  are stored on the run row (migration 30) and served as optional `outcome`/`narrative` on
  `GET /v1/activity`; they are never recomputed on read. `GET /v1/runs/{id}/steps`, behind the
  `activity_run_steps` feature, returns the run's `tool_step` events grouped by their `agent`: MAIN (0),
  then each sub-agent the CLI started (1, 2, ... by start order). The steps are the ones task 547 records
  and nothing more: a start is the `subagent_start` step under the agent that started it, and a
  sub-agent's own calls are its MCP calls' steps, stamped with its number through the call id, so they
  carry a target and outcome like the main agent's. The start's `subagent` tool call drops its input once
  the parser has read `subagent_type`, so the sub-agent's instructions never ride in a run event. API
  stays 3; the new feature value and step fields need a `stable-*` tag before the engine sends them to
  shipped apps.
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
- **Owner steering (task 340):** a message the owner sends while a chat run is working is stored
  at once with its own queued run, as before, and delivered to the running run at its next MCP
  tool boundary: after the tool result is built, one atomic store claim takes every queued owner
  message in the same conversation — only while that run is still running and is an interactive
  chat run (no schedule), so parallel tool calls race and exactly one result carries the notes,
  and the memory tidy endpoint, which has no steering store, never steers. The model sees one
  extra text block after the tool result (result text and error flag untouched), each message in
  order inside an `<owner_message>` fence under a line saying the owner sent it while the run was
  working and it steers the current reply; the base prompt says owner messages can arrive this
  way. A steered run ends `done` with `chat_started` set, a terminal `Done` event and
  `runs.steered_into` naming the run that received it, so its watchers see started then done; it
  gets no activity row, and the transcript keeps the owner message where it was sent, before the
  reply that answers it. `steered_into` rides additively on the message and created-run responses
  (API 3). If the run ends or stops before any boundary, nothing is claimed and the queued run
  starts next, as it did before steering. A queued skill run (task 236) is never steered: the claim
  takes only the queued messages before the first one, and the rest start as their own turns.
- **`web_fetch` (task 325):** Max's own read-only fetch, for a page, a PDF or a text file whose text is
  all that is wanted. It reaches public http and https addresses only, on ports 80 and 443, follows at most
  3 redirects, and allows 15 s for one hop and 30 s for the whole call. The body is read raw and decoded here:
  one gzip or deflate layer at most, 5 MB decoded (a longer body is cut, not refused). Every hop is checked
  before a byte is sent, and the socket connects to the address that was checked, never to a name a resolver
  could answer again; the local network, this Mac and site-local IPv6 are refused. A PDF is read by a separate
  worker process: 250 pages, 200,000 characters and 20 s, and the tool waits up to 30 s for it. The page's
  text, its title and its final address reach the model inside the same `web_content` fence the browser tools
  use, so one prompt rule covers both. Two limits stay: the wire bytes of a response are not capped (only the
  deadlines bound them), and the PDF worker's memory is not capped.
- **Apple Mail (task 612):** `mail_search` (inbox, sent or drafts, by subject or sender, newest
  first), `mail_read` (one message by the opaque ref a search returned; the ref's sender and subject,
  shown on the read card, are signed with a per-process key, and a forged or older ref shows only
  the Message-ID) and `mail_draft` (a new
  mail, or a reply to a ref) run JavaScript for Automation through `osascript`, the script on
  stdin and every input one JSON literal, so no word of a mail is in argv or spliced into code.
  All three are Mac control in the policy, and until conversation taint (task 319) lands each
  call asks in every mode, Full Auto included (a Block refuses; the card is the Mail app's). A
  draft card's body is in `command` rows, so its push and Mac notification are open-only.
  Reads come back in a nonce `mail` fence, which the base prompt names with the other fences. A
  draft is saved into the owner's own Drafts and stops there: no tool, script or argument can
  send, and the reply shows a `mail_draft` card the apps open in Mail (`message://<Message-ID>`)
  to edit and send. The draft's Message-ID is kept only when exactly one new draft with its
  subject appeared, and the hidden compose window is closed after the save. The draft's
  Message-ID, chat and run are stored (`mail_drafts`, no address, subject or body); a sweep every
  five minutes, only while a draft from the last 30 days exists and only while Mail is already
  running, posts a reply that names a draft in In-Reply-To or References into the drafting chat
  once, as an assistant message with a `mail_reply` card. The message text is fixed words; the
  reply's sender and subject live only on the card. The sweep starts one hour before its
  persisted mark (`mail_reply_mark`; the oldest pending draft when there is none), pages forward in
  6-hour windows (lower bound inclusive, upper exclusive), splits a window that held more than one
  batch and scans its older half first, and advances the mark only after a window's replies are
  delivered. It reads in batched Apple Events and checks that Mail still runs before each. It is skipped while Mac control is Blocked
  in any mode or the policy is unreadable, while the scheduler hold is on and while Stop
  everything runs; a Stop everything or shutdown during a sweep stops it before the Mail call and
  before each chat write. A Mail tool's history digest is a fixed line ("read one mail"), so no
  mail text is kept in `tool_digest` or the history summary. Errors are fixed words chosen by
  osascript's error number; no mail text reaches a log, a step or diagnostics. Gmail and Outlook
  stay with task 247.
- **Messages (task 611):** `messages_read` reads the newest iMessage chats (or one by its chat id) from
  `~/Library/Messages/chat.db`, opened read-only (`mode=ro`, so a code still in the write-ahead log is seen;
  `immutable=1` only when that open fails) with `query_only` on; a body kept only in `attributedBody` is decoded
  from its typedstream. Full Disk Access for MaxAgent is required and a missing grant is a typed refusal naming
  the pane, never a hang (macOS never prompts for it). Chat text is fenced in `<messages>` with a nonce like web
  content. `messages_send` takes a phone number, an ASCII email or a one-person chat id (lookalike letters,
  direction and zero-width characters, control characters in the text and group chats are refused before the
  gate), goes through the gate as `send`, and asks in every mode while the chat is tainted; until taint lands
  every chat counts as tainted, so every send asks. The card shows the recipient and the whole text, invisible
  characters as escapes like a shell command, in `command` rows, so every push and Mac notification for it is
  open-only. It sends through `osascript` with the recipient and text as arguments, never in the script
  source, and reads back only an error number.
  `one_time_code` needs the run's current tab on an http(s) page; with none it refuses. It returns only the
  newest code from the last ten minutes whose message names that page's host, or a domain that host sits under,
  as a whole token with Unicode-aware boundaries (so an IDN name never names its ASCII tail, and a
  user-content host under the same registrable domain gets nothing; the card names the full host), its sender and age — never the message —
  and refuses when the tab moved to another host while the card waited, or when different senders texted
  different codes for that host. `messages_read` and `one_time_code` ask in every mode until taint lands,
  and all three tools fall under Mac control, so its Block refuses them. Mail has no reader on main;
  `incoming_since` is the seam a Mail reader would fill. Contact names are a `NameLookup` seam that answers nothing until contact lookup
  (PR #514) lands. Both reads report to `maxd.agent.taint.note_untrusted_read`, a no-op until task 319. No
  message text reaches a log, a step, Activity or a diagnostics line; steps record `app_read`/`app_act` with
  no target; the stored tool digest keeps their names and outcomes only.
- **`watch_video` (task 331):** a video's captions as `[m:ss] text` lines, through the same public-only fetch,
  gate category (web browsing) and `web_content` fence as `web_fetch`. A YouTube address is read through the
  watch page's caption tracks (timedtext, asked for as WebVTT), preferring the asked language and a written
  track over an automatic one; any other address through its `<track kind="captions|subtitles">` files, or as
  a WebVTT file itself. A video with no captions answers that it has none: nothing is guessed from the title,
  and the video or its sound is never downloaded. Its result is untrusted text, so it is a taint source
  (`maxd.agent.taint.TOOL_TRUST`); a drawing from `generate_image` is the run's own and does not taint.
- **`generate_image` (task 331):** drawn mode only. The model writes SVG or an HTML page that draws on a
  canvas; Max renders it to PNG in a headless browser started for that one drawing (the engine's own
  Playwright channel, a fresh temporary profile, never Max's): the context is offline and aborts every
  request, a content-security policy is the document's first element, the page is `about:blank` (no `file:`
  reads), and WebRTC cannot connect directly. An SVG is shown as a `data:` image, which runs no script. The
  PNG (at most 2048 px a side and 5 MB, five per reply) is stored as an attachment row naming the run that
  drew it (the task 331 migration), and the run's reply claims it in the transaction that writes the reply, so it
  arrives in the message's `attachments` like an upload; a run with no reply leaves it to the unclaimed
  sweep, and a device can never claim a drawn row. The model sees the picture in the tool result. Photo
  mode needs a paid image API and is not built. Showing a reply's attachments in the apps is not built yet.
- **History across turns (task 338):** Max stays stateless — no CLI session — so a run's tool
  calls and short results are stored as a digest with its assistant message (migration 27) and
  travel inside that turn in later histories, under a `[Tool record from that turn]` header the
  prompt names as data, not instructions. The digest is engine-internal: the API never sends it,
  and private runs (memory tidy, text jobs) never store one, because their tool results can hold
  memory text or private input. History has a budget (24,000 characters, digests and summary
  included): past it, older turns fold extractively — one short line each, tool record kept —
  into a summary stored on the conversation with the last folded message as its watermark, and
  the newest twelve turns stay verbatim unless they alone pass the budget; the latest turn never
  folds. Folding is a pure function, no provider call. The summary carries no taint yet: that
  arrives with task 319, and until then a summary is only as trusted as the turns it folded,
  which the prompt rule above covers.
- **Approval gate:** two modes per conversation and per schedule, under the owner's
  permission policy (see [Permissions](../permissions.md)). The gate reads the policy on
  every check: an explicit Ask or Block applies in every mode, Full Auto included,
  while Inherit follows the mode. Block refuses without asking; Ask pauses for a
  decision. Each check, and the per-step `live` re-check inside a multi-step act,
  reads the policy and the run state in one statement on one connection, off the
  event loop, so a locked database waits in a thread instead of holding the loop.
  `ask_risky` pauses on paying, sending messages or mail, deleting and changing system settings, and asks on the Mac
  or by an actionable push on the phone. The gate classifies the resolved target (element name and role, URL, form
  fields), not the bare call, using Dot's payment guard as the starting point. A browser button
  no label pattern reads is judged deterministically by its form (`gate/judge.py`): icon-only in a
  content form sends, in a search form it searches, and an unreadable label in a content form — or
  an icon with no recognisable form — is unknown and asks instead of allowing. A known
  non-sending label stays harmless in a form, including one that only opens a file chooser or
  stages a file ("Attachment", "Dosya ekle"), because the upload itself has its own gate; a
  label that also carries a commit word ("Upload and send") still asks. A model judge
  would sit behind that same function, consulted only on unknown; it is not built because a
  provider call per click breaks the 200 ms p50 gated-call budget, and if it ever is, its failure
  must keep the unknown verdict, never fall back to allowing. The agent's `schedule_create` and
  `schedule_delete` ask on a card in every mode (task 326; see [Schedules](schedules.md)): a schedule
  runs the agent unattended later, and until conversation taint (task 319) and the `run_commands`
  category (task 320) land every chat counts as tainted. Create sits under System settings and delete
  under Delete, so a Block on either refuses without a card; `schedule_list` never asks.
  Regardless of mode: web page text
  and desktop views enter the prompt tagged as untrusted data, and Max never types into password fields or
  operates system security prompts (macOS blocks most of that anyway).
  Max fixes the run ID, approval mode and schedule ID when execution starts. Each local Claude process receives
  its own temporary MCP token in its environment; Max keeps only the token's hash and revokes it before
  recording the terminal event, including when a run fails or is cancelled. Tool handlers receive the verified
  context from the HTTP request. Interactive runs freeze the conversation's mode when they start; risky actions
  in `ask_risky` wait up to ten minutes for one paired-device decision. Denying or timing out prevents other
  risky attempts in that run. Approval summaries quote the resolved target and leave typed contents out.
  Pending approvals expire when the run stops or on engine recovery. A scheduled `ask_risky` run asks the same
  way: it stays in flight, its activity row reads "Waiting for your approval" with the schedule's name and
  carries the approval's id, so the apps open the Approvals panel on that approval from the row, and it
  continues or fails once the owner decides. When the approval resolves, the same row becomes the run's
  finish row and drops the id. The row's `detail` keeps the English sentence for older clients. `state`
  says what the row is: `waiting` while the approval is pending, `running` while the run is still in
  flight, then `finished`, `failed` or `interrupted` once the run ends. Running rows come only with
  `include_running=true`, because an app that predates the state fails to decode the whole feed on one;
  without it the feed lists finished runs and waiting scheduled runs as before. A running row covers
  every queued or running run, chat or scheduled; its `detail` names the tools the run has used so far,
  its `actions` stay empty until it uses one, and a chat run waiting on an approval carries its id.
  `approval_summary` carries the raw approval summary without the prefix, so the apps format their own
  localized "Waiting for your approval: …" around it; the other rows carry no summary; `detail` retains
  tool names or legacy English error text for older clients.
  The apps localize known run codes in Activity, Feed, streamed replies and stored history; only an
  unknown code displays the engine's diagnostic. Optional `error_detail` supplies stable context for
  owner stop, daemon restart, schedule-provider mismatch and desktop readiness; a `quota` error
  carries `resets_at`, the epoch second its usage window resets, so the apps word the reset time
  in the owner's language and time zone instead of parsing the English message. Engine-owned Activity
  titles use an optional `engine_title_kind` so older apps can still read the original `title_kind`. `title_kind` says what a row's `title` is: the run's prompt, or
  one of the engine's own fallbacks (`scheduled` and `chat` when no prompt is left, `restarted` when a
  restart cut the run short, `memory_tidy` for the memory tidy run). The apps format the fallbacks from
  their catalog and show a prompt title as it arrived; `title` keeps the English text for older clients.
  A row without its `title_kind` still fails to decode; a `title_kind` the
  apps do not know reads as unknown and shows the row's title as it arrived
  (see Versions).
- **Progress watchdog:** every MCP tool result is judged by a pure
  `observe(history, call, result)` over the run's earlier calls. The same call
  failing three times in a row (or succeeding three times with the identical
  result), two calls alternating A-B-A-B with the identical result on each
  side every round, or five tool failures in a row append a nudge to the tool
  result; the pattern continuing appends an ask (stop calling tools and ask
  the owner in the reply), then a stop: later tool calls are refused without
  running and the run ends with a `no_progress` error. Its message is the
  reason, kept in the stored detail and the log; the apps word `no_progress`
  from their own catalog, so the reason's tool names stay out of the chat
  bubble, the Activity row and the push. A changed approach, a success, or a
  changed result while polling clears the pattern, so scrolling and looking
  at each new screen is progress. Results are compared as returned, so a
  result that differs on every call is never identical twice. That holds for
  every result fenced with a per-call nonce (browser and desktop views, also
  after a navigate, a find or an act; `calendar_events` and `reminders_list`;
  `goal_list`, `goal_create`, `schedule_list` and `schedule_create`; a
  `memory_recall` that finds something) and for results that count (the file
  name of a `browser_screenshot`, the revision of a `memory_append`). For
  those calls the watchdog catches a call that keeps failing and a streak of
  failures, while calls that succeed and change nothing end only at the run's
  time limit. A pending result is waiting, not looping, and never counts
  toward a repeat or a cycle: the tool marks it with the typed `pending`
  flag on its `ToolResult`, never by its text. `shell_poll` of a background
  job that still runs and `one_time_code` before the text with the code
  arrives are pending; `browser_wait_text` needs no flag, as its view is
  fenced with a per-call nonce. A finished poll or a found code is not
  pending, so the same answer five times in a row still stops the run. A
  chat stopped as `no_progress` pushes a fixed body the phone words from its
  catalog ("Stopped: Max kept repeating the same step without getting
  further."), never the reason. Separately, a silence watch
  fails a run after 600 seconds with no provider output and no tool working
  (`timed_out`, with a `timed_out_silent` error detail so the apps word it
  apart from a wall-clock timeout); approval waits never count toward it.
- **Vault:** the signed Keychain helper's path comes from `MAX_VAULT_HELPER_PATH`, set by MaxAgent and read
  at call time; when it is missing or empty the vault is unavailable, with no fallback and no cached
  values. The engine speaks one JSON object per invocation over stdin/stdout (see
  `engine/src/maxd/vault/protocol.py`); values never appear in argv or in any log line.
  `vault_list` returns metadata for the current tab's top-level host only, and `fill_secret(ref, field)`
  fills a saved password in an isolated world (`Page.createIsolatedWorld`, world `max-fill`) in the
  element's own frame, which Python resolved and origin-checked first; the fill fails closed on any
  setup failure, with no main-world fallback. The entry's metadata is read before the gate, so a
  host mismatch refuses before the gate is asked, and the URL the gate judged travels into the fill
  (a page that moved on refuses as changed). One check — owner control, then the gate's live check —
  runs before the field is resolved and again immediately before the secret is sent, with no await
  in between. The model never sees the value, its length or the account. A filled value and its
  encoded forms (WHATWG form encoding, `quote_plus`, JSON-escaped, matched case-insensitively;
  digits-only, spaced and dashed forms for card-like values only) are redacted out of every
  model-bound string for the rest of the run — one run only, so a later run can see an echo left
  behind, for example in a URL — password and card-field values are hidden in every page read,
  `desktop_look` screenshots of the visible Max Chrome window are not masked after a fill (their
  text is redacted, the image is not), maxd refuses to start with `DEBUG` containing `pw:`, a
  non-empty `PWDEBUG`, `DEBUGP` present or `NODE_OPTIONS` carrying `--inspect`, and Playwright
  tracing is never enabled. Each fill writes one
  `vault_fill` run event carrying the length only (see `docs/vault.md` section (b)).
  Browser and desktop actions release the input lock while the gate is deciding. They re-check the live target
  and stop if it changed; an action the classifier marks risky has to be sent on its own, in either mode.
- **Notifications:** maxd sends APNs pushes directly with the owner's `.p8` key (no server): run finished, approval
  needed (actionable), run blocked, run failed, schedule disabled, SOUL.md changed. An approval push carries the
  `APPROVAL` category (Allow and Deny) only when every category the approval covers is one every supported app
  knows (`CATEGORIES_KNOWN_TO_SUPPORTED_APPS` in `approvals/types.py`); an approval covering a newer category
  carries `APPROVAL_DENY_ONLY` (Deny only), and an app too old to have registered that category shows no action,
  so the lock screen never offers Allow for an approval the app cannot describe. A category moves into the known
  set when the API version that introduced it becomes the oldest supported; Run Commands is still outside it. An
  approval whose card has a Command row, or whose title key does not name the whole action (a memory, goal or
  schedule write, the generic card), carries `APPROVAL_OPEN` (Open and Deny, no Allow) whatever its categories. Each device stores the
  APNs environment of its build with its push token. Approval and blocked-run pushes are Time Sensitive when
  iOS permits it; every other push stays Active. Pushes with a known chat group by its opaque ID, never by
  preview text or run ID. Signed iPhone builds require the Time Sensitive Notifications capability and matching
  provisioning; verify Focus delivery on a signed device.
  The APNs host (sandbox or production) follows the phone, not a Mac-wide setting. A chat run pushes its finished reply
  (the first words as the body, the `conversation_id` beside it) or why it failed, and only when no device held the
  run's event stream: a device reading the stream already has the reply on screen. A chat the owner stopped and a
  used-up usage window stay silent there, since the stop is the owner's own act and the window has its own push.
  A blocked run pushes once per usage
  window, and only for runs the owner can open; when the provider said when the window resets, the blocked
  push also carries `resets_at` (epoch seconds) beside the unchanged body. A schedule counts its failures in a
  row (a success or switching it on resets the count; a blocked, desktop-readiness or account/network
  (`auth`/`entitlement`/`transient`) run never feeds it): the
  first failure after a success pushes once, the rest of the streak stays silent, and the tenth switches the
  schedule off and pushes the final message. The count is kept whether or not pushes are configured. A finished push carries the prompt
  excerpt as its title; when the run has no prompt left the phone looks the "Scheduled work" title up in its
  own catalog, and when the run left no reply it looks "Finished." up the same way, so no English text the engine built reaches a Turkish screen.
  Tapping a finished push opens its chat (`conversation_id`); its `RUN_FINISHED` category also offers a reply
  text input that needs an unlocked device and sends the answer to that chat (task 461, `docs/architecture/apps.md`).
  Allow or Deny on an approval push is sent before
  the phone tells iOS it is done; one that does not reach maxd posts a local "couldn't allow/deny, open Max" notice.
  The phone registers its token again on every connection that reaches maxd.

## Working through a failure

A chat in **Run without asking** makes safe assumptions instead of presenting a clarification.
If there is no safe assumption, it does only the safe part and reports what it left undone.
The normal approval broker, policy Blocks, device proof and separate private-data rules still
apply. A blocked or denied operation is not a reason to try another tool or account.

In any tool-enabled chat, the prompt allows at most two different recovery routes within
90 seconds of an ordinary failure, within the run's usual deadline. The model does not retry
an outward action with an uncertain result until it has checked whether that action happened.
The daemon does not auto-retry a different action on the model's behalf.

The provider emits up to three redacted `recovery_step` events after a failed route. These include
only the call ID, a channel category and the outcome, not the arguments or returned text. Older
apps skip the new event. Both apps show the rows in the conversation while following the run.
