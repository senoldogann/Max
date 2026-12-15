# Max architecture: engine and API

One file per area; a feature changes only its own file.

## Parts

- [Shape](engine-api/shape.md): the diagram and why this shape.
- [API](engine-api/api.md): FastAPI, device tokens, the OpenAPI contract, run stop, time limits and concurrency.
- [Conversations](engine-api/conversations.md): the chat list, one chat, its change token, delete and revising a turn.
- [Approvals](engine-api/approvals.md): listing and answering approvals.
- [Secret cards](engine-api/secret-requests.md): the `request_secret` cards and their routes.
- [Pairing and devices](engine-api/pairing.md): pairing codes, offers, exchange and the device list.
- [Signed hooks](engine-api/hooks.md): `POST /hooks/{schedule_id}` and the hook secret.
- [Problem reports](engine-api/reports.md): `PUT /v1/reports/{id}` and `maxd-reports`.
- [Composer attachments](engine-api/attachments.md): the upload routes and attachments on messages.
- [Library listing](engine-api/library.md): `GET /v1/library`, the files Max keeps a record of.
- [Diagnostics](engine-api/diagnostics.md): the typed lines in `diagnostics.jsonl`.
- [Store](engine-api/store.md): the SQLite file, migrations keyed by `user_version`, `prompt_version`.
- [Run artifacts](engine-api/run-artifacts.md): `GET /v1/runs/{run_id}/artifacts/{artifact_id}`.
- [Settings](engine-api/settings.md): `settings.json`, `GET` and `PUT /v1/settings`.
- [Owner data](engine-api/owner-data.md): the privacy summary, export and erase routes.
- [Chat message queue](engine-api/chat-queue.md): messages sent while a reply is active, stop everything.
- [Crash recovery](engine-api/crash-recovery.md): interrupted runs, resume and the data dir lock.
- [Versions](engine-api/versions.md): the API version, the contract gate, `GET /v1/version` features, guarded routes, open enums, migrations and backups.
- [Project](engine-api/project.md): repository layout, porting from Dot and build order.
- [Push](engine-api/push.md): the APNs kinds, payloads and tokens (draft).

## Engine (maxd)

- One process, one asyncio loop. Blocking calls leave the loop: desktop accessibility reads and input run on one
  dedicated desktop worker thread; store reads and writes and the desktop live capture's start and stop run on
  asyncio's default thread pool (`asyncio.to_thread`).

## Conversation pins

When version features include `conversation_pinning`, send a pin-only PATCH
(`"pinned": true` or `"pinned": false`) to `/v1/conversations/{conversation_id}`.
Pins sort first without changing the last activity. Absent `pinned` means unpinned.

## Operations

- **Local health report:** run `maxd --health-report` with the same `MAX_DATA_DIR` as the engine for
  JSON counts of successful and failed runs in each of the last two 24-hour UTC windows, plus
  the current queued and running counts. The command opens the existing database read-only: it
  does not start the engine, migrate the store, or read chat text or logs. If it cannot read the
  store, it reports a SQLite error category and exits nonzero rather than printing zero counts.
  It also checks the configured Claude Code executable with `--version` and reads the
  latest published release from the provider's [GitHub releases](https://github.com/anthropics/claude-code/releases/latest).
  The public request carries no credentials or local version. Either check can fail with a
  fixed reason; update availability is unknown unless both versions are valid. The command
  does not send reports, install updates, or change the configured update channel.
  In the health command and the nightly report, `repair_proposals` gives one fixed reason
  and manual step per failed version probe. These are suggestions, never executed actions.
  Run counts and a newer version alone are not diagnoses; the report does not infer a
  disk or privacy problem that it did not measure.

- **Secrets:** provider keys and the APNs key live in the macOS Keychain, read by maxd; never in files, logs, the
  repo or the phone.
- **Logs:** structured JSON lines on stdout and in `~/Library/Logs/Max/`, rotated, 14 days. Values in fields,
  secrets never logged. HTTP request records report method, route template, response status and time to
  response headers. Writes log at info, including rejected mutations; server errors log at warning.
  Other reads, including rejected polls, do not log an access line. Local MCP transport records only 5xx responses.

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
