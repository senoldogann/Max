# Max architecture: engine and API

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
  engine so launchd starts it again with the new values; a dev `uv run maxd` only stops. While a run is active
  the PUT is refused with 409 unless the body sets `restart_now`, and once the file is saved the engine takes
  no new chat message (503, as during any shutdown) until it has restarted. A file that cannot be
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
  If one run cannot be stopped, every other run is still stopped, the request answers 500, and that run's
  chat starts none of its waiting messages by itself: they wait until that run is stopped, the owner sends
  that chat another message (the oldest waiting message starts first) or maxd restarts. A stop-everything
  request is cancelled only when maxd shuts down while it runs (requests still running two seconds into a
  shutdown are cancelled; a client that disconnects or times out cancels nothing, and the clients do not
  retry it). Its remaining stops then finish before the shutdown does, as if it had not been cancelled: no
  waiting message of a chat in its snapshot starts, then or after the restart. Only the answer is lost, and
  a stop that fails is logged. A queue advance that
  fails on a transient store error (locked, busy, I/O) is tried again after 1, 5 and 15 seconds, then logged
  as `chat_advance_failed`.
- **Crash recovery:** launchd keeps MaxAgent alive; on start maxd marks runs that were in flight as
  interrupted (one `interrupted` error event each, which the apps show in the chat and Activity; no push is
  sent), leaves owner messages that were still waiting in the queue, and deletes any `.system-prompt-*.txt` a
  crashed run left in the data dir. maxd holds an exclusive lock on `<data dir>/maxd.lock` from start until
  the process ends, so a second maxd on the same data directory writes one `data_dir_in_use` log line and
  exits with status 1 before it opens the store.
  Schedules are idempotent per slot.
- **Versions:** maxd and the apps exchange one shared API version, currently API 3. Only tagged
  builds are a supported pair: the contract gate (`engine/tests/support/api_compat.py`) compares
  `engine/openapi.json` with the newest `stable-*` tag's own committed copy for both pairs (old
  app with new engine, new app with old engine), and breaking differences need the API version
  bumped past the tag's; a second breaking change after that bump and before the next tag is
  excused by the same bump. The baseline is read from the tag with `git show`, so there is no
  snapshot to regenerate after a release install. What the gate cannot see is listed once, in
  `support.api_compat`'s docstring, so its green never reads as "compatible".
  `GET /v1/version` answers `api_version`, `engine_version` (the marketing version), `engine_build` (the
  installed engine's build id from `src/maxd/build-id`; null in a development checkout, which has none)
  and `chat_queue`.
  Protected device routes (SSE included) require the header `X-Max-API: 3` exactly; a
  missing or different value answers 426 with
  `{"detail": {"code": "api_version_mismatch", "error": "...", "api_version": 3}}`, where the
  sentence names the side to update: a higher header value says Max on the Mac is older than the
  app, a lower, missing or unparseable one keeps "This app is too old for your Mac. Update Max and
  try again." The apps show their own localized text.
  Exempt from the header: `GET /v1/version` (still device-authenticated, so an older app
  can discover the version and ask for an update), the public `GET /v1/health`, pairing
  exchange, the Mac listener's local pairing and settings routes, and the run-token MCP
  endpoint. The live-view WebSocket (`/v1/live`) is a protected device route too; on a
  header mismatch it cannot answer HTTP 426, so it sends
  `{"code": "api_version_mismatch", "error": "...", "api_version": 3}` with the same sentence rule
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

## Diagnostics

One support bundle, made by the engine from what is already on disk:
`maxd-diagnostics --out bundle.zip [--report ID] [--with-note] [--with-screenshot] [--with-install-log]` or
`maxd-reports export ID --out bundle.zip [--with-note] [--with-screenshot] [--with-install-log]`. A plain
export needs no database read and carries the last hour; a named report carries the report and the engine
lines of the requests and runs that report's own HTTP events name (their `request_id`, and the `run_id`
those requests were admitted as). An existing `--out` is refused, never replaced, and so is an `--out` in a
folder that does not exist: the message names the folder and no bundle is written. `--with-screenshot` on a
report whose screenshot file is gone exits 1 with one line, so a bundle never silently lacks the part the
owner asked for.

**The zip.** `manifest.json` always; `report.json` when a report was named; `engine-lines.jsonl`; `errors.json`
(the last 50 codes of those same lines, and for a report that is exactly the lines its own window covers, so
nothing older than the report's first line is in it; `"<other>"` for a code the engine no longer knows);
`install.log.tail` only with `--with-install-log` (the last 50 lines of `engine-install.log`, at most
8 KB, cleaned as described below); `screenshot.jpg` only with `--with-screenshot`. The file is mode 0600, its
temporary name is random and created exclusively, so a file or a link already at that name is refused, and it
is never written through a link.

**`report.json`.** The report body plus the row fields `status`, `received_at`, `closed_at`,
`has_screenshot` and `body_sha256`. The screenshot's absolute path is never copied. Every string of the body
goes through one pattern per field, the manifest's patterns: a route must be a template (`/v1/…`, each
segment a word or `{name}`, so no `?`, no dot and no filled id), `error_code`, `detail` and `reason` must be
lowercase tokens (`url_-1009` from a transport failure included), `device_model` an Apple model identifier
(or `arm64`/`unknown`), `app_build` digits and dots, `conversation_id` the id the store made (32 hex digits),
`screen` a name of one or two labels (`chat.messages`), `type` a Swift type name (`Array<RunEvent>`, or
empty) and `coding_path` a decoding path (empty, `[2].title`, `events.email`); anything else becomes
`"<other>"`. A token, a generic type name and a coding path cannot be told from a short name, so a value
shaped like one passes: those three are bounded, not anonymous.

**`format: 1`.** A reader refuses any other format and ignores keys it does not know. Every manifest string is
typed and pattern-checked: `report_id` (UUID v4), `app_version` and `engine_version` (digit versions),
`build_id` and `install_receipt` (a 64-digit hex build id; `install_receipt` is the build id read from the
install receipt, never the receipt file's text), `os_version` (`26.1` from iOS, or the Mac's own
`Version 26.1 (Build 25B78)`), `api_version` (the engine's, int),
`created_at`, and `selection` (`kind` is `report` or `last_hour`, with `from` and `to`; a named report uses
the earliest and latest `at` of its selected lines, and both are null when it selected none). `lines` counts
what happened: `selected`, `skipped` (not JSON, or no usable `at`) and `dropped` (a kind this format does not
know). A value that does not match its pattern is written as `"<other>"`, so a field keeps its type and says
that something typed was there.

**The allow-list.** Only typed lines leave the Mac: the diagnostics sink writes typed lines, and the export
projects each line back to the fields of its own dataclass, so a field the format does not name is left
out even if a newer or damaged writer put it there. The kinds are `run_admitted` (`request_id`, `run_id`,
`outcome`), `request_answered` (`request_id`, `method`, `route` template, `status`, `duration_ms`, `code`),
`provider_call` (`run_id`, `provider`, `model`, `duration_ms`, `status`, `code`, `tokens_in`, `tokens_out`),
`tool_step` (`run_id`, `tool`, `outcome`, `duration_ms`, `code`), `gate_decision` (`run_id`, `request_id`,
`tool`, `decision`, `category`, `resolution`, `reason`), `run_finalized` (`run_id`, `status`, `duration_ms`,
`code`). Every kept value is checked against the type its field declares: a closed set (a `Literal`,
`ErrorCode`, `ApprovalCategory`, `ApprovalResolution`) keeps only a value in it, a number only a number
(`True` is not one), `None` only where the field allows it, and a string its own pattern (`request_id` a
UUID, `run_id` and `conversation_id` 32 hex digits, `route` a template, `tool` a registry name, `provider`
the engine's provider, `model` the settings' model or `custom`). A value that does not fit is written as
`"<other>"`, so `engine-lines.jsonl` and `errors.json` agree on an unknown code. A route is the matched
template, never the filled path; a tool step names the tool, never its arguments; a fork the sink does not
know is `"<other>"`; a line of a kind the export does not know is dropped and counted in the manifest.
`maxd.log` and `agent.log` are never read into the bundle.

**Never in the bundle, in any field.** Message text, prompts, model output, tool arguments, tokens or keys,
pairing material, cookie or header values, the report note and `closed_by` (unless the owner adds
`--with-note`, which puts them in `report.json` only), the screenshot (unless `--with-screenshot`), page text,
memory or vault text, absolute paths, full URLs or query strings, tailnet host names, IP addresses, device
names, emails and push tokens. The patterns enforce the shapes: a value with an absolute path, a URL, a
query string, a space or upper case, or a host name with three or more labels cannot pass. A lower-case
word, a token-shaped value, a generic type name or a coding path can, and the two paragraphs above say which
fields take them. `install.log.tail` is the one member that is free text: it is installer output no pattern
can type, it leaves only with `--with-install-log`, and it is cleaned by rules before it is written (the home
folder in its plain, percent-encoded and `file://` spellings becomes `~`, every `scheme://…` becomes `<url>`,
any other `/Users/<name>` becomes `/Users/<user>`). Everything else in that log leaves as written, which is
why the member is opt-in: the owner should read it before sending the bundle.

**Whose report.** The Mac's local device may export any report; the phone only its own. That rule belongs to
the export route, which opens with the apps step; the two commands above open the database directly, as
`maxd-reports list` already does. A read-only connection to a stopped engine's database may leave
`maxd.sqlite3-wal` and `maxd.sqlite3-shm` beside it; the database itself is never changed. This change adds
no route and leaves `openapi.json` unchanged.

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
docs/              architecture.md, architecture/, design.md, research/
```

## Porting from Dot

Ported (adapted, split into files under 400 lines): browser snapshot pipeline (`snapshot.py`, 778), the parts of
`driver.py` and `session.py` that launch, act, settle and screencast, cookie import (`chrome_import.py`, 355;
not wired, see Browser), payment guard (`payment_guard.py`, 358), desktop accessibility, views, input, screen
state and live (`ax.py`, `views.py`, `input.py`, `screen.py`, `live.py`; the skeleton, diff and search views are
not wired, see Desktop), the Claude Code stream adapter (the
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
