# Max architecture: apps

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
  database version with the old engine stopped, and the backup's name) and removes it once the health verdict
  is in. A failed verdict first rewrites the marker as rolling back; then, with MaxAgent stopped, the failed
  tree is renamed out of the start path (to `.engine-discard-<uuid>`, deleted later with the abandoned stages),
  so no engine can start while the store moves: MaxAgent exits at every start until a tree is back. The database
  goes back from a backup at the recorded version and is verified: it must report that version, and its main
  file and `-wal` must still be byte for byte the backup's (`-shm` is an index a read-only read may rewrite, so
  it is not compared); the verdict is recorded in the marker; then the previous tree moves from `engine.old`
  into place, and the marker is removed last. Each step is judged from what is on disk and the progress the
  marker records (the replaced-database folder, written before the first file moves, and the verified restore),
  so a rollback cut off at any point is finished at the next launch before anything else and a restore never
  runs twice. A previous tree an older pass already put back is moved aside again before the database moves.
  When only the marker is left, it is cleared without stopping the previous engine. A failed or unverified
  restore, or a marker that cannot be read, is shown to the owner and keeps the marker and the backup.
  Restarting Max resumes verification after an interrupted switch, and discards a marker whose switch never
  happened.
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
- **Latest chat wins:** every chat selection (an open, the cold start, a new chat, the reopen after a delete) starts
  a new generation in the chat session. A load that ends after a newer selection, including the reload after a
  reconnect, is logged and dropped: it never replaces the open chat on screen or in the disk cache, never shows its
  error there and never marks it lost, and the spinner stays until the latest selection's load ends.
- **Pairing:** the Mac app shows a QR code with the tailnet URL and a one-time code; the phone exchanges it for a
  device token in the Keychain.
- **Tailnet exposure:** maxd binds two loopback sockets: the Mac app uses 8770; only `MAX_TAILNET_PORT`
  (default 8771) is for `tailscale serve`. The second listener does not mount pairing administration or
  either local MCP endpoint. It alone reads proxy identity headers, which do not grant authorization.
  `MAX_PUBLIC_URL` supplies the advertised pairing URL when configured. MagicDNS and HTTPS certificates
  are needed and the tailnet name appears in public certificate logs. Ports 443 and 10000 belong to
  another app and are never touched; Funnel stays off.
