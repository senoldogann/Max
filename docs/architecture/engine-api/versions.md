# Max architecture: engine and API: versions

Part of [Max architecture: engine and API](../engine-api.md).

## Operations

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
  `chat_queue`, `push_available` (the legacy APNs configuration hint), `identity_file` (whether
  IDENTITY.md is served beside SOUL.md and MEMORY.md), and `features`, the optional route
  families this engine has. An app reaches a route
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
  `push_notifier_running` reports whether this process installed its notification handler, not whether
  APNs is reachable. Apps prefer it over `push_available` when present. A paired iPhone with an
  explicit false does not offer permission, but existing push tokens can still be uploaded. When
  neither signal is present, the app keeps the older-engine behavior.
  A route added at the same API version is mergeable only as a guarded route (task 526, details and
  residual risks in [guarded-routes.md](../guarded-routes.md)): (1) the engine reports a new capability on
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
  engine that reports the capability by another means (see [guarded-routes.md](../guarded-routes.md)).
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
  The compatibility gate permits only these optional request-field additions (a closed list in
  `support.api_compat_walk`: goal `parent_id`, message `reply_to`, and the approval decision's
  `always_allow_site`, each behind a capability of the same name on `GET /v1/version`) when the engine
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
  permission categories is the only one so far). An older maxd refuses a newer `user_version` (see [Store](store.md)), so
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
  resumes into the same folder. The restored store is verified as `docs/architecture/apps/engine-install.md` (Mac packaging
  and permissions) describes; until it is, the marker and the backup stay and the owner sees the failure.
  Without a marker (a switch begun by an older app) the database is left alone and restoring it remains the
  owner's choice.
