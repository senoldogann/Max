# Max architecture: apps

## Mac packaging and permissions

The launcher is in `apps/agent/` (`max_agent.c`, its Info.plist, entitlements and LaunchAgent plist), and the
Mac app registers it in `apps/mac/AgentRegistration.swift`.

- **One app.** Max.app embeds MaxAgent.app at `Contents/Library/LoginItems/` and its LaunchAgent plist at
  `Contents/Library/LaunchAgents/` (with `BundleProgram`), registered with `SMAppService.agent(plistName:)`. One
  install, one version, shown properly in Login Items; approval state is readable in code.
- **Open at login.** Max.app also registers itself with `SMAppService.mainApp` (`apps/mac/LoginItemRegistration.swift`),
  which brings the app, its menu bar item and the approval and pairing notices back after a restart; Login Items
  lists it as a second "Max" entry next to MaxAgent. The first launch registers it (on by default); the
  `loginItemRegistrationAttempted` flag is written once the item reads on, including when it was already on, so
  turning it off later is never undone. A failed first attempt leaves the flag unset, shows the error in Setup, and
  is retried at the next launch. The Setup switch (`.maxSwitch`) always shows what macOS reports.
- **MaxAgent** is the C launcher ported from Dot (`dot_app.c`), signed with the owner's Developer ID under a fixed
  bundle id, hardened runtime, secure timestamp. Grants stick to bundle id + team id, so updates keep them. It never
  disclaims responsibility, never starts maxd through `open`, never double-forks. Its Info.plist carries every usage
  string maxd can trigger, and it has the Apple Events entitlement.
  Forwarded signals wait until the child has been assigned at startup. At exit, the launcher observes the child
  without reaping it, disarms forwarding, then releases the PID. `bash apps/scripts/test-launcher-signals.sh`
  checks the ordering with an instrumented fixture and two real startup signal cases. The latter builds a
  throwaway launcher whose account lookup can only return a temporary home. It verifies the lookup substitution
  in the binary before starting a tiny fake engine. Neither check starts the packaged launcher or engine.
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
  is in. After a failed verdict, the installer stops MaxAgent and takes the data lease before recording
  that rollback has begun. The journal is flushed before the failed tree is renamed out of the start path
  (to `.engine-discard-<uuid>`, later collected during a successful rollback or installation),
  so no engine can start while the store moves: MaxAgent exits at every start until a tree is back. The database
  goes back from a backup at the recorded version and is verified: it must report that version, and its main
  file and `-wal` must still be byte for byte the backup's (`-shm` is an index a read-only read may rewrite, so
  it is not compared); the verdict is recorded in the marker; then the previous tree moves from `engine.old`
  into place, and the marker is removed last. Each step is judged from what is on disk and the progress the
  marker records (the replaced-database folder, written before the first file moves, and the verified restore),
  so a rollback cut off at any point is finished at the next launch before anything else and a restore never
  runs twice. A previous tree an older pass already put back is moved aside again before the database moves.
  A resumed rollback holds the same lease even when only the marker is left. A failed or unverified
  restore, or a marker that cannot be read, is shown to the owner and keeps the marker and the backup.
  Restarting Max resumes verification after an interrupted switch, and ignores a marker whose switch never
  happened.
  Before activation or rollback mutates the engine tree or database, the installer also takes the daemon's
  nonblocking `maxd.lock`. If another engine holds it, the operation reports busy instead of replacing files.
  The lease is released before starting the replacement engine.
  The installer can resume an older half-completed rollback when the failed build matches the journal and
  the previous tree is already in place. A previous-version backup named in a legacy tree receipt is read
  before use; a guessed filename is not enough. If the recorded pre-install store did not exist,
  the new database and sidecars are moved into `database-replaced-*` instead of being deleted. Completion
  of that step is recorded before the previous tree returns, even if there were no files to move. A
  later retry will not move the previous engine's new store. When an older app has already put its
  settled previous tree back, its live store is kept. A missing marker does not establish that the store
  was absent. If the correct store cannot be verified, recovery stops without deleting the data.

  [APFS atomic safe-save](https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/APFS_Guide/Features/Features.html)
  protects a single namespace operation; it does not document persistence ordering across unrelated
  renames after power loss. The installer uses [`F_FULLFSYNC`](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/fsync.2.html)
  for marker and backup bytes, for SQLite recovery files when copied or moved, and for their affected
  directories before proceeding to dependent steps. Flush failures stop the transition and are logged.
  macOS accepted the calls on files and directories on the tested APFS Data volume; that does not
  establish a universal drive guarantee, or substitute for a power-loss test.

  **Blocked recovery:** Max stops the engine when it cannot verify a safe restore. For recovery files
  that need repair, Open Recovery Folder shows the existing data directory; Open engine logs explains
  which step blocked. A transient launcher error uses the ordinary retry and log controls. Do not remove the journal or replace just one SQLite file to force
  startup. To preserve everything, quit Max, stop MaxAgent and any manually started maxd, confirm
  none is running, and copy the entire recovery directory to a private location. Keep that export.
  If recovery needs its missing backup, put the verified pre-update backup back under the exact
  name in `backups/`, together with the `-wal` and `-shm` files from that same set when present.
  Do not mix sidecars between copies. Leave the live files, engine trees and marker in place so Max
  can validate and resume. If an older install did not record a backup receipt, copying a file to a
  guessed name cannot repair this state; keep the export and contact support. A successful recovery
  with only journal cleanup left still reports success; a retained journal cannot repeat a verified move.
  If the exact set is unavailable, keep the export and ask for help rather
  than discarding recovery. Retry only after the reported condition is fixed.

  The installer does not rewrite user data or roll back database migrations, except as described under
  Operations. A symlinked development engine and the existing Login Items approval are never overwritten.
- **Grants:** Accessibility, Screen Recording, Automation per scripted app, Full Disk Access to read
  Messages (task 611), and Calendar and Reminders (task 440). MaxAgent carries the
  `com.apple.security.personal-information.calendars` entitlement: under the hardened
  runtime macOS shows no EventKit prompt without it, for Reminders as well as Calendar. Input Monitoring only if an event tap is
  added. Onboarding in Max.app reads grant status from a maxd endpoint, because maxd (through MaxAgent) is the
  process that holds them. Mac Settings → Permissions reads the device-authenticated `GET /v1/permissions`
  endpoint and links to the matching System Settings pane. Refresh uses preflight checks only, without prompts;
  the one prompt is setup's Calendar/Reminders “Allow…” row, through the Mac-only
  `POST /v1/permissions/request`.
  Messages is the one scripted Apple Events target (to send an iMessage): its Automation row is read with
  `AEDeterminePermissionToAutomateTarget` without asking, and left out while Messages is not running, because
  macOS cannot answer for a closed app. `full_disk_access` is probed by opening `chat.db` (or the TCC database
  when Messages was never set up) read-only; macOS never prompts for it. Settings → Permissions on both the
  Mac and the iPhone shows a Full Disk Access row; the iPhone still leaves the Automation rows out. Mac Settings → Claude reads
  and saves the Claude model and effort through the Mac listener's `GET /v1/settings` and `PUT /v1/settings/claude`; a save stops
  maxd so it starts again with the values, and the pane says so.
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
  Mac is unreachable the app shows cached history read-only. The cache belongs to one pairing (endpoint and token):
  another pairing's cache is never shown, and unpairing deletes the cache and the pending-message journal.
  Installed through Xcode or TestFlight internal testing; no App Store.
- **Menu bar status and notices:** one app-owned poller (`apps/mac/MaxStatusPoller.swift`) reads
  `GET /v1/runs/active`, `GET /v1/approvals?status=pending` and `GET /v1/feed` together every five seconds for
  the life of the app, because scheduled work ends or waits with no window open. It is the only background
  polling loop: the approval notifier is handed each poll's pending list instead of polling itself. The menu bar
  item shows idle, working with a run count, or needs-you with the waiting approval count, and sets the Dock
  badge to that count. A newly finished, failed or interrupted scheduled run posts one local notification, titled
  by its prompt (or the app's "Scheduled work") and worded by the app's catalog; the feed rows from the first
  poll after launch are taken as already read, so a launch never replays yesterday's runs, and nothing is posted
  while Max's main window is key. Permission is asked on the first notification, never at launch.
- **Mac app:** `NavigationSplitView` + inspector, menu bar item with status and kill switch, onboarding for the
  background agent, grants, the dictation model and the iPhone access step that writes the tailnet address and
  port; pairing from a sheet in Devices. There is no cookie import in the
  app (see the Browser bullet). Dictation as on iOS.
- **Revising a message:** both apps use the shared chat timeline, so the message menu is one: a long press on
  the phone and a right click on the Mac offer "Edit" and "Ask again" on the owner's message, and "Ask again" on
  a reply. Edit puts the message's text in the composer and marks the composer as editing (a row above it says
  so and offers Cancel); sending takes the edit route and the cut transcript replaces the old turns. Ask again
  takes the regenerate route at once. Edit waits for an empty composer, so a half-typed message is never thrown
  away. The menu is offered only while the chat is idle, the engine advertises
  `message_edit` in its version features, the message reached the engine, and the chat is not read-only; the app never replays a
  revision by itself, so an ambiguous failure is left to the next load.
- **Noticing a lost engine:** while a chat is open (on the phone, while the app is in the foreground), the chat
  session polls the device-authenticated `GET /v1/version` every two seconds; two failed polls in a row, or a failed
  send, mean the engine is gone within five seconds, even while a reply streams. The public `/v1/health` route is
  never polled: it answers unpaired devices too. A lost engine leaves the chat read-only on its cached history with
  the composer off only where a message cannot wait (see **Writing while Max is unreachable**), keeps what is on
  screen, and puts a message that never reached an engine without the chat queue back in the composer. When the engine answers again the chat reloads its conversation without a relaunch; a token the engine
  no longer accepts asks the app to reconnect with a fresh one instead. On the Mac or iPhone, after an
  authenticated recovery on the same address and token, the root keeps the recovered chat, its open
  conversation, its draft and its pending sends. Only the other sessions are restarted. A changed
  address or token, API mismatch, or failed chat recovery still takes the existing replacement path.
  **Try again** on the same Mac while it is still unreachable keeps the existing offline chat and its draft.
  The next successful watch reloads that chat, even if it is older or has not had a message yet.
- **Writing while Max is unreachable:** in a chat that exists, a lost connection leaves the composer on. A message
  sent then is written to the pending-message journal (`PendingChatStore`, phase `waiting`, nothing posted) and
  shows "Waiting to send" under its bubble; the cache never holds it. A new chat, a rejected token and an API
  version mismatch keep the composer off: creating a conversation needs the engine, and the others would refuse
  the post anyway. Order: the journal is read back by (date, id) and a new entry's date is never at or before the
  newest queued one (`orderedJournalDate`), so messages post oldest first, one at a time. Duplicates: when the
  connection watch sees the engine, the queue posts each entry with `PUT /v1/conversations/{id}/messages/{message_id}`
  using the journal id as the message id, which the engine accepts idempotently; the entry is deleted only on the
  engine's acknowledgement. An entry whose post is cut off by a dropped connection stays `postedWithID` on an engine
  with the chat queue and repeats the same PUT on the next connection, so it never needs review and never becomes
  two messages. Without the queue (an old engine) the ambiguous entry still goes to review, as before.
- **Answering a finished run from its notification (task 461):** the finished-run notification carries a text input
  (`RUN_REPLY`) on the iPhone and on the Mac's local banner, built once in MaxKit (`notificationReplyAction()`) with
  `.authenticationRequired`: a reply is a full owner message, so it needs an unlocked device, as Allow and Deny do,
  and the owner still answers from the lock screen after Face ID or Touch ID. The answer goes to the chat the
  notification names, never another, through the same idempotent `PUT /v1/conversations/{id}/messages/{message_id}`
  the offline composer uses, with a message id made once when the owner types. Both apps send through MaxKit's
  `NotificationReplySender`. It stores the entry *before* the send, one 0600 JSON file per answer under
  `Application Support/Max/NotificationReplies/<pairing scope>/` (0700, excluded from backups, protected until first
  unlock on iOS, deleted on unpair), so a process killed mid-send keeps the words. A delivery removes it; a refusal
  (the chat was deleted, a 4xx) removes it with a local "not sent" notice quoting the words, and the same notice goes
  out when an entry expires (`NotificationReplyQueue.lifetime`, one day) or the cap of 20 pushes the oldest out. A
  failure that does not say maxd refused it — no client yet, a lost connection, a 5xx while maxd restarts, a 426 —
  keeps the entry with a "waiting to send" notice; the retry is the same message id, so it can never become two
  messages, and delivery takes the notice down. Tapping either notice opens the chat. While an answer waits, its
  chat shows it as a queued owner message ("Waiting to send" offline), so the owner does not type it again. The
  iPhone sends queued answers on every usable connection and whenever Max comes to the front; the Mac after every
  poll that reached maxd, after the approval banners.
- **Latest chat wins:** every chat selection (an open, the cold start, a new chat, the reopen after a delete) starts
  a new generation in the chat session. A load that ends after a newer selection, including the reload after a
  reconnect, is logged and dropped: it never replaces the open chat on screen or in the disk cache, never shows its
  error there and never marks it lost, and the spinner stays until the latest selection's load ends.
- **Pairing:** the Mac app shows a QR code with the tailnet URL and a one-time code; the phone exchanges it for a
  pending device token in the Keychain. Only the Mac's authenticated reply completes or refuses pairing. The phone
  checks again after it wakes; its polling budget pauses the wait without deleting the pending credential. **Check
  again** resumes the wait. **Start over** forgets this attempt locally; a pending row can remain on the Mac until it
  expires, or the owner can remove it in Devices. An interrupted exchange can likewise leave a pending row.
  **Unpair this iPhone** forgets only the captured pairing, after the Mac confirms removal or rejects that exact
  credential on a retry after a lost response. An ambiguous failure keeps the credentials for another attempt.
- **Tailnet exposure:** maxd binds two loopback sockets: the Mac app uses 8770; only `MAX_TAILNET_PORT`
  (default 8771) is for `tailscale serve`. The second listener does not mount pairing administration or
  either local MCP endpoint. It alone reads proxy identity headers, which do not grant authorization.
  `MAX_PUBLIC_URL` supplies the advertised pairing URL when configured. MagicDNS and HTTPS certificates
  are needed and the tailnet name appears in public certificate logs. Ports 443 and 10000 belong to
  another app and are never touched; Funnel stays off.
- **Tailnet access step.** The Mac reads its own tailnet name and forwards the port maxd listens on
  (`MAX_TAILNET_PORT`, 8771 by default) with `tailscale serve`, so a paired iPhone reaches Max at
  `https://<mac>.<tailnet>.ts.net:<port>`. The step is in the welcome window and in Settings → Engine;
  both write `public_url` and `tailnet_port` through `PUT /v1/settings`, and the engine stops and
  starts again with the values, which the pane waits out.
  - **Detection is the CLI, not a setting.** The app runs `tailscale status --json` from the app's own
    copy at `/Applications/Tailscale.app/Contents/MacOS/Tailscale`, else `tailscale` on `PATH` (the
    App Store build ships no CLI there). `Self.DNSName` gives the tailnet name and `BackendState`
    says whether the tunnel is up. A state other than `Running`, or no CLI at all, means Tailscale is
    off or not installed: the pairing sheet says so, and Max never falls back to a public address, a
    tunnel of its own, or port 443.
  - **The forward is one command:** `tailscale serve --bg --https=<port> http://127.0.0.1:<tailnet port>`.
    `--bg` keeps the rule after the command ends, `tailscale serve status` reads it back, and
    `tailscale serve reset` removes it. The port in the address the owner reads is the same port the
    forward names and the same port maxd binds, so the three are never edited apart.
  - 443 and 10000 belong to another app, so neither is served nor bound. 8770 is the Mac app's own
    loopback listener and is never a serve port. Funnel stays off, so the service is reachable on the
    tailnet only.

### Mac app at login

A login-item launch leaves Max in the menu bar, with no restored app window. Launching Max
from the Dock, Finder or Spotlight opens its main window. The menu bar's **Open Max** command
also brings it forward. The engine startup and notification listeners do not require a window.
