# Max architecture

Max is a personal assistant for one owner. The Mac runs everything; the iPhone is a remote over the owner's
tailnet. Speed of computer use and browser use comes first, then simplicity. This document is the contract every
PR follows; change it only in a PR that says why. Anything not built yet is marked **planned** where it is
described; everything else describes what the code does today.

## Shape

```text
iPhone: Max (SwiftUI, iOS 26)                 Mac: Max.app (SwiftUI, macOS 26)
   │ HTTPS via tailscale serve, APNs pushes        │ loopback HTTP      └─ Contents/Library/LoginItems/MaxAgent.app
   └───────────────────────┬────────────────────────┘                       (the launcher, LaunchAgent via
                           ▼                                                  SMAppService, holds the privacy grants)
                 maxd (Python 3.13 daemon, 127.0.0.1:8770; child of MaxAgent)
                   ├─ api        REST, resumable SSE, one binary WebSocket for live view
                   ├─ agent      runs, tool registry, approval gate
                   ├─ providers  claude-subscription (CLI), opencode-go (chat only); claude-api planned
                   ├─ browser    Playwright + CDP on Max's own Chrome profile
                   ├─ desktop    Accessibility and CGEvent input (PyObjC)
                   ├─ live       CDP screencast frames, ScreenCaptureKit → VideoToolbox H.264
                   ├─ schedules  goals, recurring and one-off tasks
                   ├─ memory     SOUL.md, MEMORY.md
                   ├─ notify     APNs straight from the Mac
                   └─ store      one SQLite file
```

Two languages, each where it is strongest: Swift for the apps and the launcher, Python for the engine.

## Why this shape

- **The engine is Python because the fast parts already exist.** The owner's previous project (Dot) delivered the
  speed the owner wants: ref-based accessibility snapshots with diffs, multi-step act calls that return the settled
  result, 60 to 120 ms settle waits, Playwright's AI aria snapshot pruned by pure functions, CDP screencast, and
  ScreenCaptureKit + VideoToolbox live view at 57 fps, 15 ms encode per frame and 1 to 1.5 Mbit/s. Max ports those
  pieces into small files (see "Porting from Dot") and leaves the rest of Dot behind.
- **Playwright has first-class Python clients, not Swift ones.** A Swift CDP driver costs months for no speed gain;
  the bottleneck is page load and the model, not the driver language.
- **TCC is solved by the launcher.** macOS attributes the grants of a child process to the app that spawned it,
  so MaxAgent starts maxd with `posix_spawn` and waits, as Dot's 72-line launcher does. A dev `uv run maxd`
  gets the grants of the terminal that starts it.
- **Native SwiftUI** because the owner's design reference is an iOS app and both platforms are Apple only.
- **Rejected:** a TypeScript daemon (rewrites the proven engine); an all-Swift engine (no Playwright); a Swift helper
  per capability (an IPC hop on every action; revisit only for a TCC problem the launcher cannot solve);
  Electron or Tauri (not native).

## Mac packaging and permissions

The launcher is in `apps/agent/` (`max_agent.c`, its Info.plist, entitlements and LaunchAgent plist), and the
Mac app registers it in `apps/mac/AgentRegistration.swift`.

- **One app.** Max.app embeds MaxAgent.app at `Contents/Library/LoginItems/` and its LaunchAgent plist at
  `Contents/Library/LaunchAgents/` (with `BundleProgram`), registered with `SMAppService.agent(plistName:)`. One
  install, one version, shown properly in Login Items; approval state is readable in code.
- **MaxAgent** is the C launcher ported from Dot (`dot_app.c`), signed with the owner's Developer ID under a fixed
  bundle id, hardened runtime, secure timestamp. Grants stick to bundle id + team id, so updates keep them. It never
  disclaims responsibility, never starts maxd through `open`, never double-forks. Its Info.plist carries every usage
  string maxd can trigger, and it has the Apple Events entitlement.
- **Python lives outside the bundle**: a uv-managed runtime and the engine in `~/Library/Application Support/Max/`.
  The launcher finds it there. This avoids signing every PyObjC and Playwright library for library validation.
  Max.app ships engine source, its lockfile and initial memory templates, plus a pinned uv binary checked at
  build time. The build writes an engine build id into the bundled source (`src/maxd/build-id`): a SHA-256
  over the bundled engine source, `uv.lock` and `.python-version`. On first launch, or whenever the bundled
  build id differs from the installed `.max-version` receipt, it prepares a relocatable environment with
  pinned Python before stopping the old engine; the marketing version alone never decides. An install from
  before build ids holds its marketing version in that receipt, so it updates once. It atomically switches
  trees, keeps the previous engine until loopback health and the authenticated `GET /v1/version` report
  that build, and restores it if startup fails. Before it stops the running engine it runs
  `maxd --schema-version` in the prepared environment and reads the database's `PRAGMA user_version`
  through a read-only SQLite connection; an engine that knows fewer migrations than the database is refused
  (`Install refused: engine schema N is older than database schema M` in `engine-install.log`), the running
  engine is left alone, and later launches of the same app re-check that receipt without preparing again.
  Just before the switch it writes `.engine-install-verifying` in the data directory (the build and the
  database version with the old engine stopped) and removes it once the health verdict is in. Restarting
  Max resumes verification after an interrupted switch, and discards a marker whose switch never happened.
  The installer does not rewrite user data or roll back database migrations, except as described under
  Operations. A symlinked development engine and the existing Login Items approval are never overwritten.
- **Grants:** Accessibility, Screen Recording, Automation per scripted app. Input Monitoring only if an event tap is
  added. Onboarding in Max.app reads grant status from a maxd endpoint, because maxd (through MaxAgent) is the
  process that holds them. Mac Settings → Permissions reads the device-authenticated `GET /v1/permissions`
  endpoint and links to the matching System Settings pane. Refresh uses preflight checks only, without prompts.
  No Apple Events targets are scripted today, so the Automation report is empty.
- **Development loop:** restart with `launchctl kickstart -k`, never `uv run maxd` from a terminal, which would
  attach the grants to the terminal.
- **macOS asks to re-confirm Screen Recording about monthly.** maxd detects it, fails desktop runs with that reason
  and pushes it to the phone.

## Engine (maxd)

- One process, one asyncio loop. Blocking calls leave the loop: desktop accessibility reads and input run on one
  dedicated desktop worker thread; store reads and writes and the desktop live capture's start and stop run on
  asyncio's default thread pool (`asyncio.to_thread`).
- **API:** FastAPI. Except for health and pairing exchange, requests carry a device token. Loopback is not
  exempt, because `tailscale serve` delivers phone traffic on loopback too. The Mac app reads its own token from a 0600 file maxd writes. Run events have a
  monotonic id in SQLite and SSE resumes from `Last-Event-ID`, because iOS kills streams in the background. The
  OpenAPI schema is committed as `engine/openapi.json`, the accepted API contract: a test fails when the
  schema the engine generates (`engine/scripts/generate_openapi.py`) drifts from it, and a breaking removal
  (path, field or enum value) against the previous committed schema passes only when
  `engine/accepted-breaking-changes.md` lists it with a reason; regenerating alone does not accept it.
  No generation step feeds the apps: the MaxKit models are hand-written and mirror the wire shapes by hand.
  The apps stop runs through
  `GET /v1/runs/active`, `POST /v1/runs/{run_id}/stop` and the `POST /v1/runs/stop` kill switch; a stopped run
  ends with one `interrupted` error event, and the kill switch ends runs without pausing schedules. A
  run that has not finished within its time limit, counted from its start (approval waits included), is
  stopped the same way, ending with one `timed_out` error event: 30 minutes for chat and scheduled runs, 5 minutes for a
  memory tidy and for a tool-free text job (ideas). At most two scheduled runs are in flight at once; when
  the Mac wakes and many slots are due together, the rest wait in slot order, unclaimed, and start as
  running ones end. Chat runs are never held back by that limit. A run without tool access (OpenCode Go)
  gets a base prompt that names no tool and says it cannot browse or save in this mode.
  `GET /v1/conversations` lists chats with at least one message by last message time,
  with a display title (null when the chat has neither a name nor a first user message, so the apps show their own localized placeholder),
  last-message preview, and `origin` (`chat` or `scheduled`, derived from whether any run in the conversation
  carries a `schedule_id`; each scheduled slot gets its own conversation). A chat the owner opened but never sent in
  is not listed: the apps create the conversation on the first send. A scheduled conversation has no
  stored title, so the list shows the schedule's prompt as its display title; when there is no prompt left
  the apps show their localized "Scheduled work" for a `scheduled` origin. A stored "Scheduled work" from
  before this change reads as no title. On a cold connect the apps open the
  newest `chat`-origin conversation, never a scheduled run's, which still opens from Feed. Its optional `query`
  matches chat names and messages case-insensitively. Conversation responses require a `title_kind`:
  `literal` preserves owner titles, `ideas` and `memory_tidy` use the apps' catalog. The English title
  remains on the wire. Renaming a chat makes its title literal; migration does not guess the
  provenance of older stored titles. Optional `text_kind` on history and `preview_kind` on the chat
  list identify the original Ideas prompt, its fixed completion line, and the memory tidy prompt.
  They are read-time hints, not stored fields. The apps localize them without changing raw
  `text` or `preview`, and do not infer them from later messages or literal chats. The tidy prompt
  shows a short label rather than internal instructions; neither that label nor the history contains
  memory contents. A new hint the app does not know reads as unknown, while an omitted hint leaves
  the literal text alone.
  `PATCH /v1/conversations/{conversation_id}` takes a new `title`, a new `approval_mode` (`full_auto` or
  `ask_risky`), or both, without changing the chat's last activity. `GET /v1/conversations/{conversation_id}`
  returns one conversation as the list shows it, even before its first message, so an app opening a chat reads
  its approval mode alongside its messages instead of fetching the whole list.
  `DELETE /v1/conversations/{conversation_id}` deletes a chat and, in one transaction, everything that belongs
  to it — messages, runs, run events and approvals — answering 204, 404 for an unknown id, and 409 while the
  chat has a queued or running run (the client stops it first). That check and the deletes share one write
  transaction, so a send accepted meanwhile either refuses the delete or finds no chat. Activity and Feed rows
  are read from runs, so a deleted scheduled chat leaves them too; stream readers of its runs are woken and
  end. No files belong to a conversation under the data dir, so the rows are all of it.
  `GET /v1/approvals?status=pending` lists
  open approvals and `POST /v1/approvals/{approval_id}/decision` with `{"allow": bool}` answers one.
  `status` repeats, so one request lists several statuses newest first across them all.
  Each approval carries its run's `conversation_id` and `conversation_title` (the schedule's prompt for
  a scheduled run) and its `schedule_id`, so the apps can say which chat or scheduled job it belongs to.
  It also carries `categories`, the nonempty array of every applicable permission category in catalog
  order (the same array `approval_requested` events carry); the single `category` is the most specific
  one, kept for older readers.
  **Pairing and devices:** the Mac's local token can create a five-minute, single-use code at
  `POST /v1/pairing`, list offers at `GET /v1/pairing/pending` (each with `expires_at`, when silence revokes it), and approve or deny at
  `POST /v1/pairing/pending/{id}/decision`. The local `GET /v1/pairing/events` stream sends
  `pairing_pending` snapshots for the prompt. Each pending offer and each listed device carries
  `proof_key`, true when the device enrolled a proof key, so the owner sees before approving whether
  that device will later be able to loosen permissions; the key itself is never sent. `POST /v1/pairing/exchange` is available on both
  listeners. It rate-limits attempts before parsing, caps requests at 4 KiB, and returns a pending credential. It cannot call the API
  until approved; denial or two minutes without approval revokes it. `GET /v1/devices` lists active
  devices. `DELETE /v1/devices/{id}` removes a paired device from the Mac, or from the device itself,
  and closes its open run and live streams. The Mac credential cannot be removed through this route.
- **Problem reports (API 2):** Local and paired devices may submit `PUT /v1/reports/{id}`.
  There is no HTTP read or delete endpoint. Authenticate and check new-report budget before reading the bounded
  request stream (6 MiB). Each report includes a UUID v4 `id` matching the path, UTC `created_at`, a 1–4000
  character `note`, `platform` (`ios` or `macos`), `app_version`, `app_build`, `os_version` and
  `device_model` (1–64 characters each), integer `api_version` (at least 1), a `connection` state (`live`, `lost`,
  `stale_token`, `unavailable`, `offline`, `needs_update`), `screen` (a short lowercase identifier),
  nullable `conversation_id` (up to 64 characters when present), `events`, `previous_session_events` and nullable base64 `screenshot_jpeg`.
  Each event list holds at most 200 items; together they serialize to at most 64 KiB. Every event has a UTC
  `at` and a `kind`: `http` (standard method, route ≤200, status, ms, optional error_code ≤64 and request_id UUID v4),
  `stream` (event:
  connect/disconnect/reconnect/decode_failure, detail ≤200 characters), `connection` (from, to, reason
  ≤200), `decode` (type ≤100, coding_path ≤300), `screen` (screen), or `poll` (route ≤200, status, count).
  Store assigns `device_id`, `engine_version`, `received_at`, canonical `body_sha256`, `status`
  (open/closed), `closed_by` (up to 512 characters), `closed_at` and `has_screenshot`. A new submission
  returns 201 and its ID. An identical retry (even from another authorized device) returns 200 with
  the ID; missing optional fields and explicit nulls hash alike. Different content under the same ID returns
  an empty 409. Invalid input returns a fixed 422.
  Only new reports count against 30 per device per hour. At most 200 reports may be open and screenshot
  storage is capped at 500 MiB; 507 includes the current counts. The screenshot only accepts JPEG
  signature bytes and at most 4 MiB; no image decoder runs. Files are in `reports/` (0700) as private
  0600 JPEGs, excluded from Time Machine on macOS. A committed report whose screenshot is missing
  can repair it on identical replay; a closed report's deleted screenshot is never restored by replay.
  The local `maxd-reports list [--status open|closed]`, `show <id>`, `close <id> --by <text>`,
  `reopen <id>` and `delete <id>` work with an existing `MAX_DATA_DIR` even while maxd is stopped.
  The CLI never creates or migrates a database. Closing commits the report update before deleting the
  screenshot. The API logs metadata counts only, never the note, events or JPEG;
  a valid optional `X-Max-Request-Id` becomes `request_id` on an existing access-log line without enabling
  logs for successful polls. An older API 2 daemon without intake returns 404; the apps retry later.
- **Runs and the loop:** with the Claude subscription, `claude -p --output-format stream-json` owns the loop and
  calls Max's tools through a loopback MCP server with Claude Code's built-in tools disabled; the approval gate runs
  inside those MCP handlers. maxd runs no tool loop of its own: `opencode-go` is chat only, and an API provider
  with a maxd-owned loop is **planned**. Tool schemas are defined once in Python.
  The loopback `/mcp` endpoint accepts only the bearer issued to the current run, not a paired device token.
  The one built-in tool a chat or scheduled run gets is the CLI's own `WebSearch` (owner's decision): web
  searches use it instead of a search engine in Max's browser, and its call reaches the run events as
  `web_search` (a "searched the web" step). Opening pages, clicking and signing in stay on Max's browser tools;
  `WebFetch` and every other built-in stay off. The memory tidy run and tool-free text jobs get no web search,
  and neither does a run that starts while Web browsing is Block in Permissions (an unreadable policy counts as
  Block). The CLI's search cannot pause for a card, so Ask leaves it on; a Block set mid-run reaches the next run.
  The base prompt follows the provider: a provider without its own search keeps searching in the browser.
- **Providers:**
  - `claude-subscription`: the unmodified Claude Code CLI signed in with the owner's own plan, personal use on the
    owner's Mac only. A used-up 5-hour or weekly window fails the run with that reason and a push; nothing silently
    switches provider.
  - `claude-api` (**planned, not built**): Messages API with prompt caching and the owner's Console key. The
    name exists in the schedule and store schemas and in MaxKit, but settings refuse it as the configured
    provider and no Messages API provider runs today.
  - `opencode-go`: OpenAI-compatible Chat Completions, **chat only** (owner's decision): it streams chat
    replies and runs with no tools and no approval gate, so it cannot act on the Mac. Tool calls for it are
    not built.
  - Default: `claude-subscription` (owner's decision). A schedule runs on the configured provider: creating
    or updating one pinned to another provider is refused, and a body that omits the provider gets the
    configured one. No other providers until the owner asks.
- **Approval gate:** two modes per conversation and per schedule, under the owner's
  permission policy (see [Permissions](permissions.md)). The gate reads the policy on
  every check: an explicit Ask or Block applies in every mode, Full Auto included,
  while Inherit follows the mode. Block refuses without asking; Ask pauses for a
  decision.
  `ask_risky` pauses on paying, sending messages or mail, deleting and changing system settings, and asks on the Mac
  or by an actionable push on the phone. The gate classifies the resolved target (element name and role, URL, form
  fields), not the bare call, using Dot's payment guard as the starting point. Regardless of mode: web page text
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
  Browser and desktop actions release the input lock while the gate is deciding. They re-check the live target
  and stop if it changed; an action the classifier marks risky has to be sent on its own, in either mode.
- **Browser:** Max launches branded Chrome with its own profile over `--remote-debugging-pipe`, so there is no
  "Allow" dialog and schedules run unattended. The owner signs in to sites inside Max's Chrome window. Max's
  Chrome uses the real macOS Keychain key (`Chrome Safe Storage`): the launch drops Playwright's default
  `--use-mock-keychain` and `--password-store=basic` switches, so the profile's cookies are not encrypted
  with the public mock key and copied owner cookies decrypt under the shared key. A cookie
  import adapter exists (`browser/profile/import_cookies.py`: it copies the owner's Chrome cookie files while
  Chrome is quit), but nothing calls it: no route, CLI or app entry, and onboarding does not offer it. Max
  does not attach to the owner's running Chrome: runs stay in Max's own profile, one tab per run under the
  one profile lock. Reading = `aria_snapshot(mode="ai")` → viewport filter → wrapper
  strip → overlays first → diff → 9,000 character budget, all pure functions. `browser_find` searches the whole page,
  past the viewport and the budget, for matching lines and links (absolute URLs) in the same fence and budget,
  through the same gate as a look; only the refs it shows become actable. `browser_act` runs up to 10 steps and returns
  the settled diff. `browser_check` finds a human check (checkbox, Press & Hold, Turnstile, hCaptcha, reCAPTCHA),
  presses it only after the gate approves that exact check, and ends as passed, challenge, unreadable, none or
  unfinished; an unfinished check leaves the tab open (up to ten minutes past the run's end) and returns a cropped image
  for the owner. The document title is labeled separately from visible headings, inside the same untrusted
  view and budget. Two browser tools return an image: `browser_check`'s cropped JPEG of an unfinished
  check, and `browser_screenshot`, a PNG of the run's tab's viewport, read through the gate like a look
  and saved as `<data_dir>/runs/<run_id>/screenshots/screenshot-<n>.png`. A download a run's tab starts
  (a click, or an address that serves a file) is copied to `<data_dir>/runs/<run_id>/downloads` under a
  safe, unique name, and the next result names it with its size; it is never opened. Chrome's download
  progress cancels one past 200 MB mid-transfer, and nothing of it is kept. Actions and navigations wait
  up to 60 s for the downloads they started. A file chooser is intercepted, so no native dialog opens;
  the run's next result says it opened, and `browser_upload` answers the run's latest chooser on its
  current tab. Files from the run's own downloads folder go as web browsing; any other file is a Send,
  one absolute path per call, shown in full on the approval card. Chat attachments do not exist in the
  engine yet. The tools and live view share one session and profile, but every run
  owns its own tab: it opens on the run's first browser action, every tool acts only on that
  tab and its own view and refs, and it closes when the run ends. When a run's page closes, crashes, or
  disconnects, its dead handles are discarded and its next action opens a fresh tab. Page refs from the old page
  are invalid; an interrupted action is not replayed. Each run's browser tools take that run's own lock, so a run
  waiting on a long `browser_check` never holds another run's tools; launching and closing the browser stay on
  one profile lock. A tab the run's own `browser_act` opens (`target=_blank`, `window.open`) becomes the run's tab, and the tab that opened it stays until the run ends, so the run falls
  back to it when the new tab closes; a tab a page opens by itself stays in the background and closes with the
  run. Dialogs are answered at once: dismissed, except that a `confirm()` raised by a step the gate passed as a
  commit (pay, send, delete, settings) is accepted. Each new tab and dialog is a notice, fenced as page text, at
  the top of the run's next view. No page gets clipboard access: long text is inserted as one input event.
  Opening or reading a page on the owner's own network (by its address, in every spelling Chrome accepts, or by
  the address it was served from) is System settings in the gate; a click or redirect that lands there is not
  read until a gated look. maxd's own ports are never opened.
- **Desktop:** accessibility snapshot with stable refs, a full view capped at 8,500 characters on every look,
  `desktop_act` with up to 25 steps, accessibility press before pointer clicks. A locked screen or sleeping display
  fails desktop runs fast with that reason; browser-only runs continue. A skeleton view for dense windows and diffs
  between looks are **planned**: their pure functions are in `desktop/view/`, but `desktop_look` does not use them.

  The accessibility adapter exposes `desktop_look` and `desktop_act` through the local tools endpoint. It reads a
  running app's focused window. It only acts on refs from the latest view, by accessibility actions and
  pid-targeted events, so the app may stay behind the owner's front app and nothing is activated for a click,
  typing or a scroll. A separate focus step brings a running app forward, and so does input while Max itself is
  frontmost; either way the app the owner had in front is put back after the batch unless the owner moved on.
  Input whose target is Max or MaxAgent is refused. Protected dialogs and secure fields are not operated.
  There is no allowlist of apps Max may control: any running app's focused window is in reach, through the
  gate.
  The adapter takes no screenshots and does not request Screen Recording. Desktop readiness checks Accessibility and
  Screen Recording and reports the missing grant before the first desktop operation. To check it on an unlocked
  test Mac with both grants, run `uv run pytest -m mac tests/integration/test_desktop_mac.py` and
  `uv run python bench/desktop_act.py` from `engine/` with no other TextEdit work in progress.
- **Live view:** one binary WebSocket carries both streams: browser = CDP screencast JPEG frames; desktop =
  ScreenCaptureKit → VideoToolbox H.264. Played with `AVSampleBufferDisplayLayer` on the phone; after returning from
  background the phone flushes and requests a key frame. The Mac app shows the same two streams in its inspector's
  Live panel. Capture runs only while someone watches; it follows the newest run's tab, or the run a watch names with
  `run_id`, and shows the idle state while no run has a tab. Sending taps or keys from the phone is not
  implemented: the live view forwards no input, and the owner acts in the Mac's own window. The browser live preview is capped at 1024 × 640 and 42 fps; larger
  JPEGs slow delivery to target 1.96 Mbit/s of frame data, and a quiet page emits frames only when it changes.
  The browser preview does not resize the browser viewport.
  **Desktop wire:** after the existing device-token message, a connection sends `{"watch":"desktop"}` with
  optional maximum dimensions, `{"request_key_frame":true}` to resynchronize, or `{"stop":true}`.
  The desktop client sends cumulative `{"desktop_ack":sequence}` for the latest frame enqueued to its
  decoder, at least every 100 ms while receiving. At most five desktop frames are in flight. A full window
  drops new frames; after 500 ms without ACK progress the host waits until outstanding frames are acknowledged.
  Delivery after a gap starts with a forced key frame. Invalid, backwards or future ACKs close with 1008.
  **Owner control:** a connection sends `{"control":"owner","run_id":…}` to take control of one run and
  `{"control":"agent","run_id":…}` to hand it back; the host answers `{"control":holder,"run_id":…}` with who
  holds the run now. The run is the owner's while any connection holds it, and a connection that closes hands
  back every run it held. While the owner holds a run, its input tools (`browser_navigate`, `browser_act`,
  `browser_check`, `browser_upload`, `desktop_act`) are refused with `error [owner_has_control]`, never queued;
  looks (including `browser_screenshot`) still work. The check runs before the tool, again after the gate
  answers, and before each step's input. After a hand-back, `browser_act`, `browser_upload` (the pending chooser
  may be one the owner opened) and `desktop_act` on a view of that surface taken before it (even one taken
  while the owner held control) are refused with `error [view_before_release]` until the run looks again; a
  `browser_screenshot` counts as a look. The state is per run, in
  memory, and dropped when the run ends; it does not stop another run from using the desktop.
  The browser stream does not use acknowledgements. One viewer selects one stream at a time. Desktop uses the same 32-byte big-endian Max frame header as
  browser: kind 2, frame type 2 for a key or 3 for a delta, with a sequence and Unix-millisecond timestamp.
  A key payload is a big-endian uint16 avcC length, the avcC configuration (SPS/PPS), then one AVCC access unit.
  A delta payload is one AVCC access unit. NAL lengths are four-byte big-endian. After a drop, the viewer
  waits for a new key frame. The first viewer's dimensions set the shared capture, capped at 1280 × 800.
  The desktop path checks the active display, lock state and Screen Recording without prompting; desktop
  errors send a JSON `code` and `error` before closing with 4501. Missing grants use `screen_recording_required`.
  Five seconds with no complete or explicit idle sample ends a frozen capture with `desktop_unavailable`.
  If native stop times out, the adapter detaches its output and invalidates the encoder; it logs the failure
  rather than claiming that macOS completed the stop.
  The encoder targets 36 fps and 1.5 Mbit/s, with no B-frames. On a granted, unlocked test Mac,
  use `uv run python bench/live_desktop.py` from `engine/` to measure fps, bitrate and encode p50/p95
  over the real WebSocket. The native test is opt-in: `MAX_RUN_DESKTOP_LIVE=1 uv run pytest -m mac
  tests/integration/test_desktop_live_mac.py`. Browser JPEG and its messages are unchanged.
  Benchmark
  the stream with `bench/live_browser.py --headless` and compare click latency with
  `bench/browser_act.py --headless --motion` with and without `--live`.
- **Goals and schedules:** a goal has a title, category, status (`tracking`, `active`, `done`), a one-line progress
  note the agent updates, and zero or more schedules. A schedule is cron or one-off and declares whether it needs
  the desktop. Missed runs while the Mac slept run once on wake, within a late limit: a cron slot more than 12 hours late is dropped and the next slot runs instead, and a one-off more than 7 days late is skipped, with the skip recorded as a `too_late` Activity row. Each run is an ordinary run with the schedule's
  approval mode and provider. The device-token-protected `/v1/goals` and `/v1/schedules` endpoints manage both
  records. Unlink or remove schedules before deleting a goal. One-off times are stored in UTC. Cron uses five
  numeric fields in the schedule's IANA timezone: a local minute DST skips runs at the next valid minute
  (every skipped minute of that hour collapses to that one run), and repeated minutes
  run once at their earlier occurrence. A new schedule whose body names no timezone gets the Mac's own
  zone, never UTC by default; if that zone cannot be read the request gets a 503 with the reason. A cron whose
  wall-clock slots come closer than 15 minutes is refused (`cron_too_frequent`), in the ideas flow's proposals
  too, and at most 20 schedules may be on at once (`too_many_enabled_schedules`); both codes are what the apps
  localize. A scheduled run's provider prompt carries a firing frame ("This is a scheduled run firing now; do
  the task, do not set up a schedule.") that is never stored in its conversation. Creating, editing or deleting a schedule wakes the scheduler immediately.
  It also checks at least once a minute while the Mac is awake. An error in one schedule is logged without
  stopping the others. After sleep or a restart, it starts only the latest missed slot. Each slot and its fresh chat, prompt and run
  are stored together before the model is invoked. A slot is consumed when its run is stored, so if starting
  that run then fails the slot does not fire again: a scheduled run starts at most once. While a schedule is
  blocked on a provider mismatch, missed cron occurrences collapse to the latest one; the earlier ones do
  not run when the provider matches again. A stored schedule whose provider no longer matches the
  configured one is skipped without consuming its slot and lists a `blocked`; when the provider
  matches again the skipped slot runs at the next tick, so a one-off runs late rather than never, up to the 7-day limit above. A locked
  or sleeping display for a desktop schedule is recorded as a run error. An `ask_risky` schedule keeps that
  mode, and so does its chat: it waits for the owner's decision on each risky action instead of running
  it as `full_auto`.
- **Memory:** `SOUL.md` and `MEMORY.md` in `~/Library/Application Support/Max/` are the source of truth, plain
  Markdown the owner can edit. Both go into every system prompt, each in a section whose opening and closing
  tags both carry its revision (a SHA-256 prefix of the file), so the file's own text cannot forge the end; the
  prompt says only that exact closing tag ends a section and that the memory section is the owner's notes:
  data, not new instructions. In the prompt copy, any tag-like `soul` or `memory` inside a file (opening or
  closing, with spaces, invisible characters, fullwidth letters or look-alike brackets) is escaped. A result
  that hands a file back to the run gives its text unescaped, inside the same unforgeable fence.
  The sections are followed by a `<context>` block with the owner's local date, weekday, IANA time zone and
  locale. The block changes once a day, so the system prompt stays cacheable; the hour and minute go into the
  latest user turn the provider receives, as a `[Current time: HH:MM]` line that is never stored in the
  conversation. Both are read when the run starts: the Mac's zone (`TZ`, else the `/etc/localtime` link) for a
  chat, the schedule's zone for a scheduled run, and the Mac's locale (`NSLocale`, cached by Foundation, so a
  change needs a maxd restart). A zone that cannot be read fails the run with an `unavailable` error that says
  why, rather than a guess.
  A daily-rhythm line in the block tells the model to fit the reply to that hour (early morning
  brief, midday plain, evening wrap-up, late night short and quiet) without announcing it or assuming from
  the clock alone that the owner is awake, asleep or working. Tone scenarios (filler, preaching,
  over-asking) are pinned by `tests/support/tone.py`: scripted-provider tests prove the checker catches
  the bad shapes, and the same scenarios marked `live` grade the real provider's replies.
  The agent edits them through two tools and tells the owner when it changes SOUL.md; the first SOUL.md change
  in a run also sends a `soul_changed` push with a fixed title and none of the file's text. `memory_append` adds
  one bullet to MEMORY.md. When the owner corrects Max, or a run fails through Max's own mistake, the prompt has
  Max append one short lesson to MEMORY.md (never SOUL.md) and say so in one line of its reply. `memory_write` replaces a whole file with nonempty content and must name the revision
  the run read: Max re-reads the file inside the write and replaces it only while it still has that revision,
  the same compare-and-swap the owner's editor uses. Otherwise nothing is written and the result carries the
  current text and its revision to read again. Each tool result names the file's new revision. A memory write
  is in the Memory category; a SOUL.md write is in System settings too, so a Block on either refuses it. A
  SOUL.md write asks in every mode, Full Auto included (owner's decision); no Allow relaxes it below Ask. The
  approval card shows the text to append, or for a whole-file write a short line diff, bounded; the diff runs off
  the event loop and reports only line counts when the changed part exceeds 200 lines or a side exceeds 64 KiB.
  A SOUL.md write whose added and removed lines do not fit on the card in full is refused before any approval,
  and the tool asks for one small SOUL.md change per write.
  A tool write to MEMORY.md over 16 KiB can start a separate "Tidy up memory"
  run in Activity. It gets its own MCP endpoint (`/mcp/memory-tidy`) with a per-run token from a separate token
  set, so it reaches only a MEMORY.md rewrite tool, never browser, desktop, goals or SOUL.md, and `/mcp` refuses its
  token. Only one runs at a time; it waits at least ten minutes after the last finish, including across restart.
  Before a whole-file agent write and before each tidy, Max keeps a private copy in `memory-backups/` under
  its data directory, the ten latest per file. A run's write copies the file only when it is not what that run
  itself last wrote, so one run keeps its starting state and any edit made by someone else since, and cannot
  rotate older copies out. A copy equal to the newest one is skipped, and a write whose compare-and-swap fails
  copies nothing. Tool writes run on a worker thread; the final check, the copy and the replace happen under
  one process-wide lock that the owner's editor also takes. An append only adds text, so it is not copied. The rewrite refuses to
  overwrite a file that changed since the backup; if the file grows during the run, Max logs the two sizes and
  never rolls back the owner's edits.
  The Mac's Soul and Memory inspector lets the owner read each Markdown document and save an edit. The
  device-authenticated API requires the digest of the version the owner opened; a changed file must be reloaded,
  not merged or overwritten. Owner edits are logged by file and byte count only.
  A search index is added only when MEMORY.md no longer fits the budget. The prompt copy of
  MEMORY.md is capped at that 16 KiB budget: over it, the first 75% and last 25% stay, cut on line
  boundaries around a marker naming the omitted bytes, and a whole-file `memory_write` is first
  handed the full current text and its revision (writing nothing) so the middle is never dropped
  silently; the next write naming that revision proceeds. Under budget the prompt is unchanged.
  `memory_recall(query)` searches past chats over the folded message text (migration 15, Turkish
  folding included): terms must all match in a chat, falling back to any term; at most five chats,
  newest activity first, each with its live title, last-activity date and up to three short
  snippets, the whole result fenced as untrusted excerpts and capped at 6,000 characters. The
  current chat, scheduled-run chats and engine conversations (tidy, ideas) are excluded. It is in
  the Memory category, so a Memory Block refuses it, but it never asks. No summaries are stored;
  they become a later version only if recall quality falls short.
- **Notifications:** maxd sends APNs pushes directly with the owner's `.p8` key (no server): run finished, approval
  needed (actionable), run blocked, run failed, schedule disabled, SOUL.md changed. Each device stores the
  APNs environment of its build with its push token, so
  the host (sandbox or production) follows the phone, not a Mac-wide setting. A blocked run pushes once per usage
  window, and only for runs the owner can open; when the provider said when the window resets, the blocked
  push also carries `resets_at` (epoch seconds) beside the unchanged body. A schedule counts its failures in a
  row (a success or switching it on resets the count; a blocked or desktop-readiness run never feeds it): the
  first failure after a success pushes once, the rest of the streak stays silent, and the tenth switches the
  schedule off and pushes the final message. The count is kept whether or not pushes are configured. A finished push carries the prompt
  excerpt as its title; when the run has no prompt left the phone looks the "Scheduled work" title up in its
  own catalog, and when the run left no reply it looks "Finished." up the same way, so no English text the engine built reaches a Turkish screen.
- **Feed and ideas:** `GET /v1/feed?limit=N` lists finished scheduled runs, newest first. It derives titles
  from the original schedule prompt and summarizes the run's last text-bearing model turn, not its
  earlier narrated steps or later messages in the same chat. `title_kind` says whether a title is the run's
  prompt or the engine's own fallback when no prompt is left; the apps format the fallback from their catalog,
  and `title` keeps the English text for older clients. A row without its `title_kind` still fails to decode;
  a `title_kind` the apps do not know reads as unknown and shows the row's title as it arrived (see Versions). The Claude CLI stream puts a blank line
  between model turns in chat and marks the first text delta of each later turn for the Feed. Runs
  recorded without turn markers keep their existing summaries.
  Ideas come from active goals and MEMORY.md through the configured provider, without tools. The built-in
  check can start one visible Activity run per local day after 09:00 in the Mac's zone; it skips a fresh
  install with no goals or personal memory; a failing check is logged at most once a UTC day. `POST
  /v1/ideas/refresh` starts or joins one run and returns its id, or a 503 with the reason when the zone
  cannot be read. The job gets the same `<context>` block as a run and writes recurring ideas' crons in that zone;
  each idea keeps the zone it was written in (ideas stored before zones were kept were written in UTC).
  The Ideas list publishes only validated batches and keeps up to 20 suggestions in a private local file.
  Dismissing an idea removes it and keeps a hash of its kind, prompt (case and spacing ignored) and cron,
  the latest 500 of them, so a later batch cannot bring it back. Accepting a chat starts it with approvals
  for risky actions. Accepting a recurring idea saves a disabled schedule in the idea's zone for the owner
  to review; no model-proposed schedule starts on its own.
  One idea is built in: a morning summary schedule at 08:30 in the Mac's zone, in Turkish for a Turkish locale and
  English otherwise. The scheduler heartbeat offers it at most once a local day, with no provider, goals or memory
  needed, unless it is open, was dismissed in either language, or a schedule is already a morning summary (the
  starter itself, or a daily cron at a 05:00–11:59 hour whose prompt asks for a summary, brief or digest).
  Accepting it is like any recurring idea: a disabled `ask_risky` schedule. An accepted starter counts as
  dismissed, so it is never offered again, even after the owner deletes its schedule.
  The apps do not accept: tapping an idea, the built-in one included, puts its title and why in the chat
  composer for the owner to edit and send, and dismisses the idea so it is not offered again.
- **Store:** one SQLite file (conversations, messages, run events, activity, approvals, goals, schedules, devices).
  Migrations keyed by `PRAGMA user_version`. No ORM. A chat or scheduled run records `prompt_version`, the
  `PROMPT_VERSION` of the system prompt it was built with, when its provider call starts; memory tidy and ideas
  runs use their own prompts and record none. A unit test hashes the prompt templates and fails when their text
  changes without a new version. A store whose `user_version` is newer than
  this maxd knows is refused untouched at startup, so a rollback never runs on an unknown schema.

## Operations

- **Secrets:** provider keys and the APNs key live in the macOS Keychain, read by maxd; never in files, logs, the
  repo or the phone.
- **Settings:** each setting comes from its `MAX_*` environment variable, then `<data_dir>/settings.json`
  (version 1, strict schema), then the default; an empty environment variable or file value counts as unset.
  The file holds only `provider`, `opencode_go_model`, `public_url`, `tailnet_port` and the three APNs ids; it
  never holds `data_dir`, `log_dir`, `host`, `port`, a key or a token, which stay in the environment or the
  Keychain. Only maxd writes it: `GET /v1/settings` returns the values, their source and `file_problem` (null
  when the file is fine; otherwise `path`, `setting` and `reason`, never a value; the name is `setting`, not
  `key`, because the log formatter redacts a field called `key`), and `PUT /v1/settings` on the Mac listener
  validates with the same schema, merges the keys in the body, writes atomically with mode 0600 and stops the
  engine so launchd starts it again with the new values; a dev `uv run maxd` only stops. A file that cannot be
  read, parsed or validated is logged at error, reported as `file_problem` and ignored, so maxd starts with the
  values it can trust and a later PUT repairs the file.
- **Chat message queue (API 2):** a device may post while a reply is active. The engine commits the owner
  message and its run together, then claims the oldest waiting item only when that chat is idle. Different
  chats can still run independently. The prompt sees only its owner message and earlier turns, not later
  waiting messages or work stopped before its turn. A running reply's approval still blocks that chat.
  Devices discover support from the optional `chat_queue` capability on `GET /v1/version`.
  The native clients save a private, per-pairing pending message under Application Support before clearing
  the composer. Retrying `PUT /v1/conversations/{id}/messages/{message_id}` with the same UUID and text is
  safe. A rollback to a daemon without the PUT route cannot accept a duplicate. The POST route remains for
  older clients. A different chat or text for an existing UUID fails with 409. An ambiguous legacy POST is
  kept for owner review, not resent automatically. Acknowledgements and linked owner history use the same
  `run_state` values: `queued`, `running`, `done`, `error`. Legacy rows may omit the field. Replies and error
  events are bound to that run, not to message timestamps. `GET /v1/runs/active` lists unfinished work with
  `status` (`queued` or `running`). Both intentionally count for the forced settings-restart check, because a
  settings change can also invalidate the provider selected for waiting work.
  The optional SSE query `include_started=true` signals actual start without assigning a
  resume ID to the state cue. An older client receives only the previous event types. Max fixes the approval
  mode at claim, never silently switches providers, and records the reply, terminal event and status atomically.
  Stop everything ends waiting work along with current runs, without starting it as a side effect of stopping.
- **Crash recovery:** launchd keeps MaxAgent alive; on start maxd marks runs that were in flight as
  interrupted (one `interrupted` error event each, which the apps show in the chat and Activity; no push is
  sent), leaves owner messages that were still waiting in the queue, and deletes any `.system-prompt-*.txt` a
  crashed run left in the data dir.
  Schedules are idempotent per slot.
- **Versions:** maxd and the apps exchange one shared API version, currently API 3.
  `GET /v1/version` answers `api_version`, `engine_version` (the marketing version), `engine_build` (the
  installed engine's build id from `src/maxd/build-id`; null in a development checkout, which has none)
  and `chat_queue`.
  Protected device routes (SSE included) require the header `X-Max-API: 3` exactly; a
  missing or different value answers 426 with
  `{"detail": {"code": "api_version_mismatch", "error": "This app is too old for your Mac. Update Max and try again."}}`.
  Exempt from the header: `GET /v1/version` (still device-authenticated, so an older app
  can discover the version and ask for an update), the public `GET /v1/health`, pairing
  exchange, the Mac listener's local pairing and settings routes, and the run-token MCP
  endpoint. The live-view WebSocket (`/v1/live`) is a protected device route too; on a
  header mismatch it cannot answer HTTP 426, so it sends
  `{"code": "api_version_mismatch", "error": "This app is too old for your Mac. Update Max and try again."}`
  and closes with code 4426 before reading any token. Conversation responses carry
  `title_kind`. A mismatch is handled before loading conversation data.
  Open enums: the engine may grow an enum without the apps shipping a new
  build, so every enum the engine owns decodes an unknown raw value into an
  `unknown` case instead of failing the whole response, and the apps show a
  neutral localized fallback for it: `ConversationOrigin`, `ChatRunState`,
  `ApprovalResolution`, `ApprovalStatus`, `ConversationTitleKind`,
  `EngineMessageKind`, `ActiveRun.Status`, `FeedStatus`, `FeedTitleKind`,
  `IdeaKind`, `GoalStatus`, `ScheduleKind`, `ApprovalMode`, `ProviderName`,
  `DeviceKind`, `PermissionState`, `ActivityKind`, `ActivityIcon`,
  `ActivityState`, `ActivityTitleKind`, `ActivityActionKind`,
  `ApprovalIcon` and `ApprovalTitleKey`. An `unknown` value is never sent
  back to the engine as the literal string "unknown": an enum that is also
  encoded for requests encodes its original raw value back, and a value
  the apps never send (such as an approval mode the chat did not set)
  stays unset. Run error codes were already open (`RunErrorCode` keeps any
  raw string), and approval categories and permission-policy ids already
  decoded unknown values instead of failing.
  Database migrations add tables, columns or indexes and keep existing data. A migration that must change a
  constraint rebuilds its table in SQLite's documented order and copies every row (the approvals rebuild for
  permission categories is the only one so far). An older maxd refuses a newer `user_version` (see Store), so
  the installer never installs one, and an engine rolled back across a migration starts only once the backup
  below is restored. A change that drops or rewrites stored data needs a separate owner-approved plan.
  Before a new engine starts, Max stops the agent and copies maxd.sqlite3 and any WAL/SHM sidecars to
  `backups/maxd-<previous engine build id>.sqlite3` and matching sidecar names in its data directory.
  The three latest backups are kept. If health fails, Max rolls back the engine and shows the backup path.
  It writes the live database only when the install marker shows the failed engine migrated it past the version
  recorded before the switch, which the restored engine would refuse at every start: with MaxAgent stopped,
  the replaced store and its sidecars move to `database-replaced-<UTC time>/` in the data directory and the
  backup is copied back. Without a marker (a switch begun by an older app) the database is left alone and
  restoring it remains the owner's choice.
- **Logs:** structured JSON lines on stdout and in `~/Library/Logs/Max/`, rotated, 14 days. Values in fields,
  secrets never logged. HTTP request records report method, route template, response status and time to
  response headers. Writes log at info, including rejected mutations; server errors log at warning.
  Other reads, including rejected polls, do not log an access line. Local MCP transport records only 5xx responses.

## Apps

- `MaxKit` Swift package: API client (REST, SSE, WebSocket), hand-written models (see the API bullet), design tokens and components from
  `docs/design.md`, Lucide icon assets.
- **iOS app:** the screens in `docs/design.md`. Dictation uses `DictationTranscriber` on device (Turkish is not in
  `SpeechTranscriber`); the locale model downloads during onboarding. Spoken replies use `AVSpeechSynthesizer` with
  an enhanced voice, sentence by sentence as the reply streams. Push-to-talk in v1. A cold start shows the cached
  chat at once, then refreshes it in one parallel round (version, chat list, the cached chat's messages). When the
  Mac is unreachable the app shows cached history read-only. Installed through Xcode or TestFlight internal testing; no App Store.
- **Mac app:** `NavigationSplitView` + inspector, menu bar item with status and kill switch, onboarding for the
  background agent, grants and the dictation model; pairing from a sheet in Devices. There is no cookie import in the
  app (see the Browser bullet). Dictation as on iOS.
- **Noticing a lost engine:** while a chat is open (on the phone, while the app is in the foreground), the chat
  session polls the device-authenticated `GET /v1/version` every two seconds; two failed polls in a row, or a failed
  send, mean the engine is gone within five seconds, even while a reply streams. The public `/v1/health` route is
  never polled: it answers unpaired devices too. A lost engine leaves the chat read-only on its cached history with
  the composer disabled, keeps what is on screen, and puts a message that never reached the engine back in the
  composer. When the engine answers again the chat reloads its conversation without a relaunch; a token the engine
  no longer accepts asks the app to reconnect with a fresh one instead. The phone over the tailnet behaves the same
  way.
- **Pairing:** the Mac app shows a QR code with the tailnet URL and a one-time code; the phone exchanges it for a
  device token in the Keychain.
- **Tailnet exposure:** maxd binds two loopback sockets: the Mac app uses 8770; only `MAX_TAILNET_PORT`
  (default 8771) is for `tailscale serve`. The second listener does not mount pairing administration or
  either local MCP endpoint. It alone reads proxy identity headers, which do not grant authorization.
  `MAX_PUBLIC_URL` supplies the advertised pairing URL when configured. MagicDNS and HTTPS certificates
  are needed and the tailnet name appears in public certificate logs. Ports 443 and 10000 belong to
  another app and are never touched; Funnel stays off.

## Repository layout

```text
engine/            uv project "maxd" (Python 3.13)
  src/maxd/<subsystem>/   one directory per box in the diagram
  src/maxd/defaults/      SOUL.md and MEMORY.md templates included in the wheel
  tests/unit/             pure functions
  tests/integration/      real Chrome, real API calls; `mac` marker for macOS-only tests
  tests/support/          shared test doubles, imported as `support.<module>`
  bench/                  speed budgets, run on the owner's Mac
apps/project.yml   one XcodeGen project: iOS app, Mac app, embedded MaxAgent
apps/MaxKit/       Swift package shared by both apps
apps/ios/, apps/mac/, apps/agent/   target sources (agent = the C launcher)
docs/              architecture.md, design.md, research/
```

## Porting from Dot

Ported (adapted, split into files under 400 lines): browser snapshot pipeline (`snapshot.py`, 778), the parts of
`driver.py` and `session.py` that launch, act, settle and screencast, cookie import (`chrome_import.py`, 355;
not wired, see Browser), payment guard (`payment_guard.py`, 358), desktop accessibility, views, input, screen
state and live (`ax.py`, `views.py`, `input.py`, `screen.py`, `live.py`), the Claude Code stream adapter (the
core of `claude_code/run.py`), APNs (`notify/apns.py`). Expected total about 9,000 lines before splitting.
Left behind: roadmap and item machinery, the web UI, Tauri, other providers and
runtimes, campaign and bot systems, custom merge and test tooling.

## Engineering rules

- Python: uv, ruff, basedpyright strict, pytest. Swift: Swift 6.2 strict concurrency, default MainActor isolation
  in the app targets, XcodeGen.
- A file stays under 400 lines and a function under 60; split by responsibility.
- Business logic in pure functions (snapshot pipeline, approval classification, schedule math, memory budget); side
  effects in thin adapters (Playwright, PyObjC, HTTP, SQLite, APNs).
- Tests: unit tests only for pure functions; integration tests against real Chrome and real provider APIs.
  CI: Linux for the engine, a GitHub macOS runner for `xcodebuild` and Swift tests, so engineers without a Mac can
  ship Swift. Mac-only engine tests (grants, desktop, live) are run by the lead on the owner's Mac.
- Speed budgets, measured by `engine/bench/` on the owner's Mac and reported in every browser or desktop PR:
  browser click to settled diff p50 ≤ 200 ms; desktop act step p50 ≤ 150 ms; snapshot ≤ 9,000 characters; live
  view ≥ 30 fps at ≤ 2 Mbit/s; act latency with live view on within 10% of off.
- No roadmap files, no item numbers, no custom merge tooling. The post office board is the plan; PRs are the record.

## Build order

1. **Skeleton:** engine with store, API, one provider and resumable SSE; Mac app chat screen streaming a reply.
2. **Browser:** Max Chrome profile, cookie import, browser engine port, browser live view.
3. **Desktop:** MaxAgent packaging and grants onboarding; desktop engine port; desktop live view.
4. **iPhone:** pairing over Tailscale, chat, approvals, live view, APNs.
5. **Life:** goals, schedules, SOUL.md and MEMORY.md, activity, voice.

Each step ends with the owner using it on the Mac before the next starts.
