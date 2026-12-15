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
                   ├─ providers  claude-subscription (CLI), opencode-go (chat and public web reads); claude-api planned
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
  last-message preview, and `origin` (`chat` or `scheduled`, mapped from the conversation's stored
  `kind` — `chat`, `schedule` or `engine`, set at creation and never changed by the runs inside it;
  each scheduled slot gets its own conversation). Engine conversations (the one ideas and the one
  memory-tidy conversation each job kind reuses) are not listed; their Activity rows open them by id.
  A chat the owner opened but never sent in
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
  `GET /v1/conversations/{conversation_id}/change` returns `{change_token}`, an opaque token derived from the
  chat's messages and runs that moves when a message lands or a run is claimed or finishes (404 for a chat that
  no longer exists). A device polls it while a chat is open and reloads when it moves; see
  `docs/chat-live-updates.md`.
  `DELETE /v1/conversations/{conversation_id}` deletes a chat and, in one transaction, everything that belongs
  to it — messages, runs, run events and approvals — answering 204, 404 for an unknown id, and 409 while the
  chat has a queued or running run (the client stops it first). That check and the deletes share one write
  transaction, so a send accepted meanwhile either refuses the delete or finds no chat. Activity and Feed rows
  are read from runs, so a deleted scheduled chat leaves them too; stream readers of its runs are woken and
  end. No files belong to a conversation under the data dir, so the rows are all of it.
  **Revising a turn:** `POST /v1/conversations/{conversation_id}/messages/{message_id}/edit` takes a new `text`
  for one of the owner's messages, and `POST .../messages/{message_id}/regenerate` (no body) asks the same turn
  again, named by the owner's message or by its reply. Either cuts the chat back to that turn: every later
  message is deleted, the cut runs stay in `runs` and in Activity, and one fresh run answers the kept turn from
  the stored history. Providers get the whole history on every run and keep no session, so the cut is the whole
  of the provider-side reset. Both answer 201 with the run, 404 for an unknown chat or message, 422 when the
  named message is not a turn that route can cut (a reply cannot be edited, a reply with no owner turn above it
  cannot be re-asked), 409 while the chat has a queued or running run (the client stops it first), and 503 while
  the engine is stopping. The cut, the new run and the message's new `run_id` commit in one write transaction. A
  revision is not replayed automatically: an ambiguous failure is left to the chat's next load. The routes are
  listed as the `message_edit` feature of `GET /v1/version`, and an app reaches them only when it is listed.
  `GET /v1/approvals?status=pending` lists
  open approvals and `POST /v1/approvals/{approval_id}/decision` with `{"allow": bool}` answers one.
  `status` repeats, so one request lists several statuses newest first across them all.
  Each approval carries its run's `conversation_id` and `conversation_title` (the schedule's prompt for
  a scheduled run) and its `schedule_id`, so the apps can say which chat or scheduled job it belongs to.
  It also carries `categories`, the nonempty array of every applicable permission category in catalog
  order (the same array `approval_requested` events carry); the single `category` is the most specific
  one, kept for older readers.
  **Secret cards:** the `request_secret` tool asks the owner for a password, API key or code on a
  private card in chat (task 576); the run waits like it waits for an approval, with the same timeout
  and stop behavior, and the `secret_requested` / `secret_resolved` run events carry the card's copy
  and outcome only. `GET /v1/secret-requests?status=pending` lists open cards,
  `POST /v1/secret-requests/{id}/save` takes `{"value": ..., "proof": ...}` and
  `POST /v1/secret-requests/{id}/cancel` cancels. A save is proved like an approval allow (target
  `secret_request:{id}`, purpose `secret_save`); a cancel needs no proof. The value crosses only into
  the vault seam (`maxd/secret_requests/vault_seam.py`): it is never stored, evented, logged, pushed
  or returned, and the model learns only the saved entry ref or the cancellation. Until tasks 309/310
  wire the signed vault helper behind the seam, a save answers 503 `vault_unavailable` and the card
  stays pending.
  **Pairing and devices:** the Mac's local token can create a five-minute, single-use code at
  `POST /v1/pairing`, list offers at `GET /v1/pairing/pending` (each with `expires_at`, when silence revokes it), and approve or deny at
  `POST /v1/pairing/pending/{id}/decision`. The local `GET /v1/pairing/events` stream sends
  `pairing_pending` snapshots for the prompt. Each pending offer and each listed device carries
  `proof_key`, true when the device enrolled a proof key, so the owner sees before approving whether
  that device will later be able to loosen permissions; the key itself is never sent. `POST /v1/pairing/exchange` is available on both
  listeners. It rate-limits attempts before parsing, caps requests at 4 KiB, and returns a pending credential. It cannot call the API
  until approved; denial or two minutes without approval revokes it. A device is active, waiting,
  expired or revoked; `engine/src/maxd/store/device_status.py` is the one place that decides which.
  `GET /v1/devices` lists active
  devices. `DELETE /v1/devices/{id}` removes a paired device from the Mac, or from the device itself,
  and closes its open run and live streams. The Mac credential cannot be removed through this route.
- **Signed hooks:** an outside caller (CI failing, an iPhone Shortcut, a monitor) starts a schedule
  now with `POST /hooks/{schedule_id}` on either listener, without a device token or the `X-Max-API`
  header; the HMAC is the only auth. The caller sends `X-Max-Hook-Timestamp` (unix seconds) and
  `X-Max-Hook-Signature: sha256=<hex HMAC-SHA256(secret, "<timestamp>." + raw body)>`, compared in
  constant time. The timestamp must sit within 300 seconds of the Mac's clock, judged on the same
  clock reading as the replay check, and an accepted signature is remembered in memory for twice
  that window after its timestamp, so the same signed
  request sent twice starts one run and the repeat answers 401; a restart forgets the set, and a
  caller that sends the same payload twice signs each call with its own timestamp. The body is raw
  UTF-8 text up to 64 KiB (413 over, 422 not UTF-8), empty allowed. Every authentication failure —
  unknown schedule, no secret, bad or stale signature, replay — answers the same
  `401 {"detail": {"code": "hook_unauthorized", …}}` and logs one `hook_rejected` line with the
  schedule id and a reason code, never the payload, secret or signature. Accepted hooks are
  rate-limited per schedule to 10 per rolling minute (429 with `Retry-After`); rejected attempts
  have their own budget of 60 per rolling minute, keyed by the path id and spent before the
  secret is read (a call that then proves itself gets its place back, and a failed Keychain read,
  503, keeps it), so concurrent bad calls read the secret at most 60 times and an unknown id turns
  to 429 exactly like a real one. Each limiter holds at most 10,000 ids, refusing a new unknown id
  with 429 at the cap, and drops expired ids at least once a minute while it is used. The schedule
  is looked up before a place is spent only when the full limiter refuses a new id, to tell a real
  id from an invented one, so any other 429 reads no database: at the cap a real schedule's id is still admitted and may add one key of its own, so a
  flood of invented ids cannot lock a real schedule out; the flood itself adds no unknown key past
  the cap. An unknown id is checked against a dummy secret for the same HMAC cost; what is left is
  the Keychain read a real id costs and, at a full cap, its admission where an invented id is
  refused, and schedule ids are 128-bit random hex, so the route does not offer enumeration. A
  disabled or provider-blocked schedule answers 409 and never starts. An admitted call answers
  `202 {run_id, conversation_id, schedule_id, state}` with state `started`, or `queued` with null
  ids while it waits behind due slots under the same scheduled concurrency cap (the scheduler
  hold holds it in line the same way); a queued call's
  payload lives in memory only, so a restart loses it; stop everything drops waiting hook calls,
  and a call that waited is re-checked at launch and dropped when its schedule was switched off,
  deleted or changed. The run is an ordinary scheduled run — fresh chat, the schedule's provider
  and desktop need, the signed-hook firing frame — but always at Ask Risky, whatever the schedule's
  mode (`HOOK_APPROVAL_MODE` in `schedules/hooks.py`): the payload is untrusted and the taint effects
  are not built, so until conversation taint lands a Full Auto schedule's hook run still asks before
  anything risky. It claims no slot, so `last_slot` and the schedule's own timing are untouched. The payload goes
  into the stored turn after the schedule's prompt, in a fenced block labelled as untrusted data
  from the hook caller; the fence grows past any backtick run in the payload. The conversation is
  tainted from its first step: `mark_hook_conversation_tainted` in `store/run_queue.py` is the seam
  that sets the flag in the transaction that creates the chat, and until conversation taint lands
  it is empty and the fence is the mitigation. The per-schedule secret (256 bits) lives only in the
  `Max` Keychain service, account `hook:{schedule_id}`, written through `/usr/bin/security -i` with
  the command on stdin so it never appears on argv, and never in the database, a log or the activity
  record. A device-authenticated `POST /v1/schedules/{id}/hook-secret` rotates it (a Full Auto
  schedule's rotation also needs a device proof, purpose `hook_secret`, as in
  `docs/device-proof.md` section 4; otherwise 403 `needs_device_proof`; a proof sent with an Ask
  Risky rotation is verified and consumed too) and returns
  `{schedule_id, hook_path, secret}` once with `Cache-Control: no-store`; `DELETE` on the same path
  removes it, deleting the schedule removes it too, switching the schedule to Full Auto removes it
  (the owner re-arms it with a proof), and `ScheduleOut.hook_enabled` says whether one
  exists without ever returning it.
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
- **Composer attachments:** a device uploads a photo, a PDF, a text file or a video before it sends the message that
  carries it (`docs/composer-attachments.md`). `PUT /v1/attachments/{id}` takes raw bytes with the client's
  UUID v4 `id`, the chat in `X-Max-Conversation-Id` and the original name, percent-encoded UTF-8, in
  `X-Max-Filename`; 201 on create, 200 on a repeat of the same body, 409 for other bytes under the same id.
  `GET /v1/attachments/{id}` returns the stored bytes with their media type and `X-Content-Type-Options:
  nosniff`; `DELETE` removes an upload no message claims and answers 409 once one does. The body is streamed
  to a temporary file in `attachments/` (0700, files 0600, excluded from Time Machine) and hashed as it
  arrives, so `Content-Length` is never trusted; a body over 200 MiB answers 413 without being read to the
  end. The engine is the authority on the type, decided by the bytes: JPEG and PNG (metadata and location
  data stripped again here, longest edge 2048 px, 5 MiB), PDF (20 MiB, at most 100 pages), a UTF-8 text
  file whose suffix is one of `.txt`, `.md`, `.markdown`, `.csv`, `.json` (5 MiB), and a video (200 MiB,
  no duration limit) whose first box is `ftyp` with an MP4-family major brand (`video/mp4`) or the
  QuickTime brand (`video/quicktime`); a malformed `ftyp` or an unknown brand is refused. Anything else
  answers 422.
  A per-device rate answers 429, a 2 GiB store quota answers 507, and a sweep on an hourly timer deletes an
  upload no message claimed within 24 hours, a row whose file is gone, and a file whose row is gone.
  `POST /v1/conversations/{id}/messages` gains optional `attachment_ids` (at most five, each an unclaimed
  upload of that chat); the message and the claim commit in one transaction, and an unknown, other-chat or
  already-claimed id, or a provider that cannot read the file, answers 422 with nothing stored and no run.
  `text` may then be empty, and unknown body fields are refused. Message responses gain `attachments`
  (`id`, `kind`, `name`, `byte_size`, `width`, `height`), empty when there are none. The run's prompt carries
  the files: the Claude CLI gets base64 image and document blocks through `--input-format stream-json`, and a
  text file goes in as nonce-fenced untrusted text for every provider. A video's bytes go to no provider:
  its fence carries a stub saying Max cannot watch videos, so a video message runs on every provider.
  Only the answered message's files are sent; an earlier message's files become a fence naming each file
  and its id. A message's non-video files together stay within 20 MiB and 100 PDF pages, and its videos
  within 200 MiB together, else `413`. `attachment_limits` publishes `video_max_bytes` and
  `video_media_types` beside the other limits; `max_message_bytes` stays the non-video total. `GET /v1/version` lists `attachments` in `features`,
  with the limits in `attachment_limits`, and the apps hide the attach button when the feature is missing:
  an older engine would otherwise answer without the file.
- **Card pictures:** a result card may carry a picture the engine fetched and stored itself (task 626,
  `docs/rich-replies.md`). The card names only a random media id; the third-party address stays in the
  engine (kept as its hash), so the app never loads from, or leaks a request to, the shop's host.
  Under Allow, only when a card names no `image_url` is its own link fetched once to find its
  picture, and that is the trade-off; with an `image_url`, only that address is fetched.
  `GET /v1/media/{media_id}` is a protected device route like the rest: it needs the device token and
  `X-Max-API: 3`, and answers the stored bytes with the row's own media type (one of `image/png`,
  `image/jpeg`, `image/gif`, `image/webp`, `image/avif`, decided by the bytes at fetch time, never the
  host's header alone), `X-Content-Type-Options: nosniff` and `Cache-Control: private, max-age=86400`.
  An unknown id, a row whose file is gone and a file whose size is not the row's all answer the same
  `404`, so the route says nothing about which pictures exist. `GET /v1/version` lists `card_media` in
  `features`, and the apps ask for a picture only when the name is listed; without it a card draws its
  letter tile. Stored pictures are a cache, not an archive: the store keeps at most 200 MiB and a save
  past the cap evicts the oldest pictures first, so a card whose picture was evicted answers `404` and
  draws its letter tile; deleting a conversation deletes the pictures only its cards referenced.
- **Library listing:** `GET /v1/library` lists every file Max keeps a stored record of, newest
  first, with the same required `limit` (1–200) the other list routes take. Each item carries its
  id, `kind` (`file`, or `media` for images — and videos once a source records them), `source`
  (`you` for the owner's attachment uploads, `max` for what Max wrote, `web` for browser
  downloads), the file `name`, its `content_type`, `size` in bytes, `created_at` and the
  `conversation_id` it belongs to (nullable). Today only attachment rows carry a complete record,
  so the list holds the owner's uploads (`you`) and the pictures Max drew (`max`); browser
  downloads and files Max wrote with its file tools keep no record with these fields yet, so their
  sources are left for a follow-up. The route is guarded: `GET /v1/version` lists `library` in
  `features`, and the apps ask only when the name is listed.
- **Diagnostics:** the engine writes typed lines to `diagnostics.jsonl` in its log folder (0600, rotated at
  8 MiB, three older files kept), never to `maxd.log`: a support bundle may carry these lines, so every field is
  a closed token, a number or an engine id, and no field is free text. Each line carries `at` (UTC) and `kind`,
  then its kind's fields. `run_admitted` (`request_id`, `run_id`, `outcome` created/replayed/queued) is written
  where a message is admitted, once per request. `request_answered` (`request_id`, `method`, `route` template,
  `status`, `duration_ms`, `code`) answers one request. `provider_call` (`run_id`, `provider`, `model`,
  `duration_ms`, `status`, `code`, `tokens_in`, `tokens_out`) is one provider stream; the stream names neither a
  status nor token counts, so those stay null and the model is `custom`. `tool_step` (`run_id`, `tool`,
  `outcome` ok/error, `duration_ms`, `code`) is one tool call, a name outside the registry written as `external`.
  `gate_decision` (`run_id`, `request_id`, `tool`, `decision` allowed/asked/refused, `category`, `resolution`
  allowed/denied/expired, `reason` owner/block/expired/policy_unreadable/ended/hard_deny/already_asking) is one approval check;
  `request_id` is the device request that decided a card, recorded only once a decision exists, and a check
  cancelled after the owner answered still writes that answer as its `resolution`, with reason `ended`.
  `run_finalized` (`run_id`, `status` finished/failed/cancelled/timed_out, `duration_ms`, `code`) is a run's one
  end line, written where its terminal event commits and before the notify that follows, so every end state
  leaves exactly one; its duration runs from the row's `created_at` to the terminal write. A row time that is
  not text, does not parse, or is after the end gives no duration anyone measured, so that run gets no end line:
  the failure is logged as `run_end_line_unbuilt` and counted. A failed sink write never fails a run; failed
  writes and unbuilt lines are counted apart (`failed_writes`, `unbuilt_lines`, their sum `failures`) so a
  manifest reader can tell a broken file from a line that was never built.
- **Store:** one SQLite file (conversations, messages, run events, activity, approvals, goals, schedules, devices).
  Migrations keyed by `PRAGMA user_version`. No ORM. A chat or scheduled run records `prompt_version`, the
  opaque `PROMPT_VERSION` id of the template set it was built with, when its provider call starts. The id is a
  hash-derived integer over the templates on fixed inputs, not ordered and not every byte sent (tool schemas
  are covered by the prompt-surface snapshot, which records the id); memory tidy and ideas runs use their own
  prompts and record none. Runs recorded before the id was hash-derived keep the old counters 1..17,
  which the id never equals. A store whose `user_version` is newer than
  this maxd knows is refused untouched at startup, so a rollback never runs on an unknown schema.

### Run artifacts (task 452)

The versioned device API serves a completed run file with
`GET /v1/runs/{run_id}/artifacts/{artifact_id}`. Local and paired devices use their usual bearer;
an artifact ID is not a bearer. Before using the route, a client must see `run_artifacts` in the `features` list in
`GET /v1/version`; an absent or false flag means this API-3 engine does not support it. Max records an opaque ID and file identity only after its browser
has fully saved a download. An internal publication entry point also accepts completed files made
by Max in the run's `outputs` folder; general file tools do not publish anything here. Old downloads
are not scanned or backfilled. A publication belongs to one run and its record is removed with that
run. The browser's local files keep their existing lifecycle. An app reply/chip is a later step.

Only the two fixed roots, `runs/<run_id>/downloads` and `runs/<run_id>/outputs` below Max's data
directory, can be opened. Every component is opened relative to held directory descriptors without
following symbolic links. Only the exact published, singly linked regular file is streamed from the
verified descriptor. The route has no directory listing, paths, or arbitrary local file reads.
It serves at most 200 MiB per artifact and four downloads at once; a stream stops if its device is
revoked. Responses are not cached, are sent as attachments with UTF-8 percent-encoded display names,
and do not permit MIME sniffing.

## Operations

- **Secrets:** provider keys and the APNs key live in the macOS Keychain, read by maxd; never in files, logs, the
  repo or the phone.
- **Settings:** each setting comes from its `MAX_*` environment variable, then `<data_dir>/settings.json`
  (version 1, strict schema), then the default; an empty environment variable or file value counts as unset.
  The file holds only `provider`, `opencode_go_model`, `claude_model`, `claude_effort`, `public_url`, `tailnet_port` and the three APNs ids; it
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
- **Owner data (`data_export`):** Settings → Privacy (both apps, listed once the engine's
  `GET /v1/version` lists this feature) reads `GET /v1/privacy`, downloads one
  `application/zip` from `GET /v1/privacy/export`, and erases from `POST /v1/privacy/erase`. The word
  `erase`, typed by the owner, is required everywhere; a paired device must also send a device proof
  with target and purpose `erase`, while the Mac's local device needs only the word, because a Mac
  without Touch ID must still be able to erase. The erase stops every run, revokes and unpairs every
  paired device, deletes the owner's rows and files, reseeds SOUL.md and MEMORY.md from the shipped
  templates, and keeps `settings.json` and this Mac's own credential so Max keeps running. The archive's
  entries and the erase's exact removals are in [Privacy](../privacy.md).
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
  If reading its snapshot of in-flight runs fails, nothing is stopped, no chat is resumed and no scheduled
  slot drains, so no queued message starts as a side effect of the failure; the pause lifts, the error
  answers the request, and the waiting messages stay waiting until the next advance or the owner presses
  Stop everything again. If one run cannot be stopped, every other run is still stopped, including that chat's waiting messages,
  which end with the same `interrupted` event as in a successful stop everything; the failed run stays
  active and visible, and the request answers 500 naming it. A message the owner sends that chat afterwards
  is new work: it queues behind the run that could not be stopped and starts when that run ends. Only a
  double failure, where ending a waiting message fails too, leaves that message waiting, held in memory:
  none of the held waiting messages starts by itself, and none ever starts afterwards. The next advance of
  the chat, whether from the owner's next message, a hand stop, or the end retry below after an owner
  message has un-held the chat, ends each held waiting message with the same `interrupted` event instead
  of claiming it; the owner's new message itself still queues and runs, and a second stop everything ends
  held waiting messages too. If that end write fails again, the message stays waiting, no claim passes it,
  and the advance retry tries again. The held mark is in memory only, with no store column: it does not
  survive a restart, so a leftover held waiting message is ordinary queued work to the resume after a
  restart and may start then. A stop-everything request is cancelled only when maxd shuts down while it
  runs (requests still running two seconds into a shutdown are cancelled; a client that disconnects or
  times out cancels nothing, and the clients do not retry it). Its remaining stops then finish before the
  shutdown does, as if it had not been cancelled: no waiting message they end starts, then or after the
  restart. Only the answer is lost, and a stop that fails is logged; a waiting message whose end also
  failed is held as above, and its mark is lost on that restart. A queue advance that fails on a transient
  store error (locked, busy, I/O) is tried again after 1, 5 and 15 seconds, then logged as
  `chat_advance_failed`; the same schedule retries ending a claimed run whose start failed and listing the
  waiting chats when the queue resumes, and that resume drains the scheduled queue whatever its chat part
  did, with a chat held back by a failed stop everything staying held across resume retries, so its held
  waiting messages stay waiting through them. If stop everything held a chat whose failed start's end
  write is still retrying, that retry still ends the row but starts none of the chat's waiting messages by
  itself: a held waiting message then waits for the owner's next message, a hand stop, a second stop
  everything or a restart, and the first three end it instead of starting it. A message the owner sends
  inside that retry window, after stop everything has finished, un-holds the chat and ends any held
  waiting message at once; the retry that ends the row then advances the chat so the owner's new message
  runs. A claimed run that still cannot be ended is logged as `chat_failed_start_end_failed` with its run
  id; new work in its chat then moves only when the owner stops that run by hand or maxd restarts, because
  a next message queues behind the still-running row.
- **Crash recovery:** launchd keeps MaxAgent alive; on start maxd marks runs that were in flight as
  interrupted (one `interrupted` error event each, which the apps show in the chat and Activity; no push is
  sent), leaves owner messages that were still waiting in the queue, and deletes any `.system-prompt-*.txt` a
  crashed run left in the data dir. A run cut off that way — or by a provider error or the watchdog, never
  by the owner's stop — can be resumed: `can_resume` on the chat failure and the activity row says so, and
  `POST /v1/runs/{run_id}/resume` starts a new run in the same conversation, briefed by a system note
  listing the steps that completed, the step cut off, and every outward call (send, delete, payment,
  desktop act and their kin; unknown tools count as outward) as one that may already have happened and
  must be checked before repeating. Read-only calls may repeat. One `run_resumes` row per original run is
  the once-only record for both that manual resume and the automatic scheduled retry (see Schedules); a
  resumed run stores no owner message, and its reply takes the cut-off failure's place in the chat. It
  answers the original owner message: that message's files travel as content, and if the resume is cut
  off too, its own failure (with its own `can_resume`) replaces the earlier one on that message. Under
  OpenCode Go, which sends only the message a run answers, nothing is resumable: `can_resume` is false
  and the route answers 409 without spending the once-only claim. `web_fetch` and `browser_check`
  count as outward (a GET can commit; the check presses a button).
  maxd holds an exclusive lock on `<data dir>/maxd.lock` from start until
  the process ends, so a second maxd on the same data directory writes one `data_dir_in_use` log line and
  exits with status 1 before it opens the store.
  Schedules are idempotent per slot.
- **Versions:** maxd and the apps exchange one shared API version, currently API 3. Only tagged
  builds are a supported pair: the contract gate (`engine/tests/support/api_compat.py`) compares
  `engine/openapi.json` with the newest `stable-*` tag's own committed copy for both pairs (old
  app with new engine, new app with old engine), and breaking differences need the API version
  bumped past the tag's; a second breaking change after that bump and before the next tag is
  excused by the same bump. The live-view WebSocket's JSON messages are typed models
  (`engine/src/maxd/live/messages.py`) exported to `engine/live-schema.json` beside `openapi.json`
  and generated and drift-checked the same way; the gate compares that file against the tag's copy
  with the same classes once a stable tag carries it (tags before task 391 do not, so the live
  comparison starts with the first tag that does). The socket's binary frames and close codes stay
  outside the gate. The baseline is read from the tag with `git show`, so there is no
  snapshot to regenerate after a release install. What the gate cannot see is listed once, in
  `support.api_compat`'s docstring, so its green never reads as "compatible".
  Decode fixtures check the same pairs behaviourally: the `decode-fixtures` job in
  `.github/workflows/apps.yml` boots a seeded engine, captures every route MaxKit calls
  (`engine/scripts/capture_decode_fixtures.py`, table in `decode_fixture_table.py`), and
  decodes this engine's fixtures with the baseline tag's MaxKit first, then the baseline
  engine's fixtures with this MaxKit. Every response enum value is carried by a fixture,
  live or synthesised and marked as such, as is every error code and code-and-detail pair
  the app words. The pairings run only while the baseline speaks the same API version; a
  mismatched baseline checks the update-needed behaviour instead.
  `GET /v1/version` answers `api_version`, `engine_version` (the marketing version), `engine_build` (the
  installed engine's build id from `src/maxd/build-id`; null in a development checkout, which has none),
  `chat_queue` and `features`, the optional route families this engine has. An app reaches a route
  behind a feature only when the engine lists that name, so a Mac whose Max has not updated yet simply
  does not offer the action, and adding such a route needs no API version bump; `message_edit` (the
  message revision routes), `attachments` (the upload routes, with the limits in
  `attachment_limits`) and `conversation_change` (the engine serves
  `GET /v1/conversations/{id}/change`, so a device polls it only when the name is listed) and
  `run_resume` (`POST /v1/runs/{run_id}/resume`, behind the chat's Resume button, which shows only
  when the name is listed and the failure says `can_resume`) and `card_media`
  (`GET /v1/media/{media_id}`, a card's fetched picture, asked for only when the name is listed) are
  listed today; `live_remote_input` gates the live socket's owner-input and finish-step messages (see
  `live.md`); `data_export` gates the owner-data routes of Settings → Privacy. An engine that predates
  `features` omits it, and every feature then reads as off.
  A route added at the same API version is mergeable only as a guarded route (task 526, details and
  residual risks in [guarded-routes.md](guarded-routes.md)): (1) the engine reports a new capability on
  `GET /v1/version`, either a boolean field declared with a default in `VersionOut` (listed in
  `optional-response-fields.json`, below) or a new name in `VERSION_FEATURES`; (2)
  `apps/MaxKit/Sources/MaxKit/Resources/guarded-routes.json` names the route (`"METHOD /path"`, the
  path template exactly as in `openapi.json`) with that capability; (3) the one MaxKit client method
  that builds the route's request takes the version answer and throws `EngineCapabilityMissing`
  before building anything when the capability is absent, and `GuardedRoutesTests` gets the route's
  case. The gate reads the list from HEAD and calls the added route compatible for the new app with
  the old engine only when the list names it, HEAD reports the capability as a plain boolean or a
  features name, and the baseline tag's engine reports no capability of that name; otherwise the
  route is breaking for that pair and needs an API version bump. The old app with the new engine is
  always compatible. What the gate still cannot see: a second caller that reaches the route without
  the client method, a capability the engine reports while the route does not work, and an older
  engine that reports the capability by another means (see guarded-routes.md).
  An added route no app calls (`NOT_CALLED` in `engine/scripts/decode_fixture_table.py`, proven by a
  scan of MaxKit's call sites) is compatible for both pairs; once the app calls it, it moves to
  `guarded-routes.json` with its capability.
  A response field is required in `openapi.json` exactly when every answer carries it, default or
  not: response models derive from `maxd.response_model.ResponseModel`, and a field the engine may
  omit is declared with `exclude_if` (task 530). So a response field added with a default breaks
  the new app against the old engine, unless the app decodes it as optional and lists it in
  `apps/MaxKit/Sources/MaxKit/Resources/optional-response-fields.json`, read from the checkout and
  proven entry by entry by `OptionalResponseFieldsTests`; capability flags on `GET /v1/version`
  take that path. A field the app never decodes is listed too, with a check that the row decodes
  without it (`hook_enabled` on the schedule routes). A response model is never a request body.
  The optional `goal_hierarchy` capability enables goal create and patch requests
  with `parent_id`; a client must omit that field unless the capability is true (including an explicit
  null when detaching). `GoalOut` can add nullable `parent_id` and `previous_status` even for old clients.
  The compatibility gate permits only these two optional request-field additions when the engine
  advertises the capability; client tests cover omission against earlier API 3 builds.
  Protected device routes (SSE included) require the header `X-Max-API: 3` exactly; a
  missing or different value answers 426 with
  `{"detail": {"code": "api_version_mismatch", "error": "...", "api_version": 3}}`, where the
  sentence names the side to update: a higher header value says Max on the Mac is older than the
  app, a lower, missing or unparseable one keeps "This app is too old for your Mac. Update Max and
  try again." The apps show their own localized text.
  The four app and engine pairings also run for real in the `probe-pairs` job in
  `.github/workflows/apps.yml`: a headless probe (`apps/MaxProbe`, its own Swift package over
  MaxKit's public API, built against the baseline tag's MaxKit and against HEAD's) runs one
  scripted session against each engine (version check, list, open, send, stream a reply, answer
  an approval, read the policy) and prints one JSON verdict line. While both sides speak the
  same API version every pairing must pass the session; once they differ, the probe must report
  update-needed naming the side the versions say to update, and the engine's 426 must carry
  `api_version_mismatch`, its own `api_version` and a sentence naming that same side
  (`engine/scripts/run_probe_pairs.py` derives the expected side from the versions, so a wrong
  side in either message turns the job red).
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
  recorded before the switch (or the store is missing after a cut-off restore, or cannot be read), which the
  restored engine would refuse at every start: with MaxAgent stopped and no engine tree in the start path,
  the replaced store and its sidecars move to `database-replaced-<UTC time>/` in the data directory and a
  backup at the recorded version is copied back, also when there is no previous tree. A restore cut off midway
  resumes into the same folder. The restored store is verified as `docs/architecture/apps.md` (Mac packaging
  and permissions) describes; until it is, the marker and the backup stay and the owner sees the failure.
  Without a marker (a switch begun by an older app) the database is left alone and restoring it remains the
  owner's choice.
- **Logs:** structured JSON lines on stdout and in `~/Library/Logs/Max/`, rotated, 14 days. Values in fields,
  secrets never logged. HTTP request records report method, route template, response status and time to
  response headers. Writes log at info, including rejected mutations; server errors log at warning.
  Other reads, including rejected polls, do not log an access line. Local MCP transport records only 5xx responses.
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
