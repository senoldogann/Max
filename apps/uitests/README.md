# UI tests (XCUITest)

End-to-end flows that drive the real Mac and iOS apps against a real local
maxd whose provider is the scripted one (`MAX_PROVIDER=scripted` behind
`MAX_TEST_MODE=1`). No pairing and no Keychain: the app
under test gets `MAX_DATA_DIR` through `XCUIApplication.launchEnvironment`
and reads the local device token file from there. The iOS Simulator shares
the Mac's loopback and filesystem, so the same path works there; a device
build has no token path and shows the pairing screen instead.

## Run locally

From the repository root, after `xcodegen generate` in `apps/`:

```sh
apps/scripts/run-ui-tests.sh
```

It runs in phases, each with its own throwaway maxd and data directory,
because the scripted provider's turns are consumed in order and some flows
mutate engine state:

1. The chat fixture with the full Mac suite, then the full iOS suite on the
   newest available iPhone simulator.
2. The approvals fixture per platform (`MAX_E2E_APPROVALS=1`), in two
   windows: allow and deny with a long one
   (`MAX_APPROVAL_TIMEOUT_SECONDS=120`), then the expire test alone with
   the short `30`. A slow runner can show the card near the end of a short
   window, and the click then lands after expiry; the expire
   test keeps the short window, so a long one there fails it instead of
   hiding an expiry regression. The Mac act window also runs the menu bar
   status test (task 446), which needs one waiting approval to see the
   needs-you state. The Mac waiting-approval phase follows on the same
   fixture, on a fresh maxd, with the longest window (`600`): the script seeds a one-off
   `ask_risky` schedule naming the scripted provider, waits until its
   run pends on an approval, then runs
   `testWaitingScheduledRunRowOpensApprovals` alone with
   `MAX_E2E_WAITING_APPROVAL=1`.
   The full-text approvals fixture
   (`fixtures/approvals-full-text.json`, `MAX_E2E_FULL_TEXT=1`) follows per
   platform: every turn asks as a SOUL.md write with a long full-text row
   (task 361).
3. The ideas fixture (`fixtures/ideas.json`, `MAX_E2E_IDEAS=1`) with only
   the Mac ideas tests, then the ideas fixture again, fresh, with only the
   iOS ideas tests.
4. The bubbles fixture (`fixtures/long-reply.json`, `MAX_E2E_BUBBLES=1`) per
   platform: one ~1,800-character reply, counted as two or three part bubbles by
   accessibility identifier (task 575). Then the long-chat fixture
   (`fixtures/long-chat.json`, `MAX_E2E_LONG_CHAT=1`) per platform: the
   test seeds 108 messages over the API, sends one more, and checks the
   reply's part is on screen (task 881).
5. The attachments phase per platform (`MAX_E2E_ATTACHMENTS=1`): a fresh
   maxd on the chat fixture each, because seeding the image message
   consumes one scripted turn and leaves a chat behind (task 574).
6. The pictures phase per platform (`MAX_E2E_PICTURES=1`) on the chat
   fixture: the test seeds a chat carrying a picture over the API
   (consuming a scripted turn), then opens the bubble picture large
   and closes it, by accessibility identifier (task 623). The seeded
   picture is the owner's own upload, since the scripted provider cannot
   run `generate_image`; a drawn picture in Max's reply goes through
   the same shared bubble view and viewer.
7. The permissions phase per platform:
   a fresh maxd per platform, because the policy is engine state and the
   test expects revision 1 before it tightens Send to Block.
8. The pairing phase (see below).
9. The Mac offline phase: a prime test (`MAX_E2E_OFFLINE_PRIME=1`)
   caches the history, the script kills maxd through the pid file
   `e2e-maxd.sh` writes in the data directory (the Mac test runner may not
   be allowed to signal another process), and the offline test
   (`MAX_E2E_OFFLINE=1`) relaunches onto the cache, where the
   existing chat's composer stays writable.
10. The Mac live-offline phase: one test
   (`MAX_E2E_OFFLINE_LIVE=1`), one `xcodebuild` invocation. The test
   sends one turn against the live maxd, POSTs `offline-live-ready`
   to the script's one-shot signal listener on 127.0.0.1:8772 (the
   sandboxed test runner cannot write the signal file itself), and
   the script kills maxd through the same pid file; the same test,
   in the same app instance, watches the not-reachable line appear
   within 10 s of the signal. Two invocations cannot work: the first
   invocation's app quits when the session ends, so no attach test can
   join it.
11. The Mac stopped phase: no
   maxd at all first. The script proves 8770/8771 are free (it never
   kills a maxd it did not start), hands the test an empty data
   directory, and runs it through the same `run_signalled_test`
   helper; the test POSTs `stopped-ready` to the signal listener,
   the script starts maxd on that directory, and the test recovers
   in the same app instance.
12. Last, the recover phases: one test per platform
   (`MAX_E2E_OFFLINE_RECOVER=1`), one `xcodebuild` invocation each,
   on the chat fixture. The test sends one turn, types a draft,
   signals the kill and waits for the not-reachable line, sends the
   draft offline and sees it waiting to go out, signals again, and
   the script restarts maxd on the same data directory and port;
   the same test then asserts within 10 s that the line is gone and
   the queued message went out against the restarted maxd. Both
   signals go through the one listener (`run_two_signal_test`), which
   serves one POST per expected name on 127.0.0.1:8772.

CI runs the same script. The Mac suite needs Automation Mode; on a personal
Mac the first run asks for the owner's password.

The script builds the engine environment once, before the phases, with
`uv sync --frozen --compile-bytecode` in `engine/`, and logs how long it
took. Each phase then starts maxd with `--no-sync`, so no phase builds the
environment inside its start wait. Both start waits are deadlines against
the clock, not a count of sleeps: 90 s for the start script's, and 10 s more
for the phase runner's (`MAX_E2E_START_SECONDS` changes both). A start that
runs out or exits prints the tail of `<data-dir>/maxd.log`; "exited" is said
only when the process is gone. A cold run therefore pays the build once, not
per phase.

The build runs before the simulator boot starts, and the boot then overlaps
the Xcode builds (task 494). A CPU-bound bytecode compile beside a cold
CoreSimulator boot took 89-200 s on the iOS job while the Mac job, which
boots nothing, did the same sync in 3 s; the boot does not need to wait for
the build, and the phases start after both.

maxd's output goes to `<data-dir>/maxd.log`, and the script prints that log
into the job log before it removes the data directory, so a failed phase's
maxd is still readable afterwards. A hand run of `e2e-maxd.sh` without a data
directory prints the same log when it exits, just before it deletes it. The
readiness check has a 2 s connect and total timeout. Before any phase reads
them, `run-ui-tests.sh` refuses a `MAX_E2E_START_SECONDS`,
`UI_TEST_LAUNCH_ATTEMPTS`, `UI_TEST_LAUNCH_WAIT_SECONDS` or `ARTIFACT_MAX_MB`
that is not a whole number of at most 6 digits or has a leading zero, and a
`MAX_E2E_START_SECONDS` or `UI_TEST_LAUNCH_ATTEMPTS` of 0. `ARTIFACT_MAX_MB=0`
keeps only the logs of a failed phase: every result bundle is dropped. A hand
run of `e2e-maxd.sh` does not check them.

## The screen tour

`apps/scripts/mac-screen-tour.sh` saves one screenshot of every Mac page, so the
Mac can be compared with `docs/design/macos.md` (macOS) and the Mac mockup without
launching it. A plain `xcodebuild test` skips the tour; `MAX_E2E_TOUR` picks its
pass:

- `chat` (the chat fixture): the welcome window, the chat with history, the Live
  view and Approvals inspectors, Activity, Feed, Ideas, Goals, Schedules,
  Settings → Devices, Permissions and Appearance, and the menu bar panel.
- `approvals` (the approvals fixture with `MAX_E2E_APPROVALS=1`): a pending
  card, then the same card in the Approvals inspector.

Each test launches the app light and then dark (`-appearance`), so one run
holds two appearances; the script runs English and Turkish, four `xcodebuild`
runs in all. Every stop asserts accessibility identifiers only, never words. The
screenshot's name is `<page>-<appearance>-<language>`, kept whatever the test's
outcome.

The PNGs are exported from each result bundle with
`xcrun xcresulttool export attachments` and renamed by
`apps/scripts/mac-screen-tour-export.py`; the folder is
`UI_TEST_ARTIFACTS_DIR/mac-screen-tour` (default
`${TMPDIR:-/tmp}/max-ui-artifacts`). The `ui tests (mac)` job uploads it as the
`mac-screen-tour` artifact on every run of the script, pass or fail. A failing
tour does not stop the export: the pages reached before the failure are still
kept, and the script exits with the test's status. `docs/mac-tour-findings.md`
holds the findings read from that artifact.

The tour needs Automation Mode, like the other Mac UI tests, and 8770/8771 free.
No Mac UI test runs on the owner's Mac: CI only.

`apps/scripts/ios-screen-tour.sh` is the iOS mirror (task 299): pairing, the
chat, a long chat at its bottom, the keyboard up, the drawer, Feed, Ideas,
Goals, the profile sheet's five segments, the schedule editor and Settings,
light and dark, Turkish and English, exported by the same script into
`UI_TEST_ARTIFACTS_DIR/ios-screen-tour` and uploaded by the `ui tests (ios)`
job as the `ios-screen-tour` artifact, pass or fail.

## What a failed phase keeps

A failed phase keeps what explains it in `UI_TEST_ARTIFACTS_DIR/<phase>`
(default `${TMPDIR:-/tmp}/max-ui-artifacts`); a passing phase keeps nothing
and its folder is removed. The folder holds:

- `run.*/result.xcresult` — the result bundle of each `xcodebuild` run in
  the phase, attachments and screenshots included.
- `run.*/xcodebuild.log` and `run.*/status` — each run's own output and its
  exit status, so a refused launch is read from the run it happened in.
- `launch-refusals` — how many Simulator refusals the phase cost, summed over
  its runs.
- `app.log` — the app's own unified log, cut to its subsystem
  (`dev.senoldogan.max`) and to the phase's own start time, which it passes to
  `log show` as the one word of `--start`, in the form the tool reads (the
  date, the time and the zone): `log show` on the Mac, `simctl spawn … log
  show` on the Simulator.
- `app-diagnostics.json` — the app's diagnostics trail. The app's client
  writes the error code of a request that never got an answer there
  (`error_code`, for example `url_-1005`), so a policy write that never
  reached maxd is explained by this file, not by `maxd.log`. On the Mac the
  file lives in the runner's home, so it can also hold an earlier phase's
  lines.
- `maxd.log` — maxd's own output for the phase, copied before the data
  directory goes (the phase log is printed into the job log as well).

A run whose Simulator refused to launch the test runner before a single test
started is run again, up to `UI_TEST_LAUNCH_ATTEMPTS` (default 3) times with
`UI_TEST_LAUNCH_WAIT_SECONDS` (default 15) between attempts, and the phase
record says how many launches were refused, on a failed phase and on one that
passed after refusals; a run in which a test started, a build failure and a
crash of the app under test are never retried. Only a Simulator destination is
retried: a Mac run that cannot launch is one failure, not three Simulator
refusals. Each attempt writes the pid of the run itself beside its status
while it runs, so a phase's cleanup and an interrupted run can stop
`xcodebuild` and not only the job that started it; the stop waits up to 30 s
for it to end, then kills it.

The run prints each kept folder with its size and the summary names the
folder. The workflow uploads the root as `ui-test-artifacts-mac-<attempt>` or
`ui-test-artifacts-ios-<attempt>` when the job fails or is cancelled, and
keeps it for 7 days. When the kept folders together are over 300 MB, the run
drops the result bundles first and says so, because a refused launch's bundle
is the largest member. The test maxd's device token is redacted from every
kept file, subfolders included, and a result bundle that holds it is deleted
whole; this is a byte search of every kept file: a result bundle keeps most of
its content compressed, so a token inside one is not found unless the bundle
is unpacked. The test runners never print the token. The collection step
says how many files it changed and how many bundles it deleted. The phase a
cancelled job stopped in is kept as the run left it, without the token search
or the size bound.

On a Mac whose own maxd holds 127.0.0.1:8770, move the test maxd with
`MAX_PORT` and `MAX_TAILNET_PORT`. maxd and the apps honour `MAX_PORT` in
test mode only (`MAX_TEST_MODE=1`), so a `MAX_PORT` left in the host
environment cannot move the owner's app; the harness hands the apps under
test both variables next to `MAX_DATA_DIR`. `MAX_UI_TEST_SIMULATOR` picks
the simulator by udid:

```sh
MAX_PORT=18770 MAX_TAILNET_PORT=18771 MAX_UI_TEST_SIMULATOR=<udid> \
  apps/scripts/run-ui-tests.sh ios
```

Run the Mac suite only on a Mac without an installed Max: the Mac app
under test still keeps its outbox, diagnostics and chat cache in the
user's `Application Support/Max` and `Caches/Max`, and installs the
engine and registers the login item at launch.

The Mac build is signed ad hoc, so the script builds it with
`MAX_MAC_ENTITLEMENTS=`: the keychain access group in
`mac/MaxMac.entitlements` needs a provisioning profile, and macOS
refuses to launch an ad hoc app that claims one. It also passes
`MAX_DEVELOPMENT_TEAM=`, so a team exported in the shell does not sign
the test build.

To run one scheme by hand, start maxd yourself and pass the data directory
through the `TEST_RUNNER_` prefix, which `xcodebuild` strips before handing
the variable to the test runner:

```sh
data_dir=$(mktemp -d)
apps/scripts/e2e-maxd.sh apps/uitests/fixtures/chat-reply.json "$data_dir" &
cd apps
TEST_RUNNER_MAX_DATA_DIR="$data_dir" xcodebuild test \
  -project Max.xcodeproj -scheme MaxIOS \
  -destination 'platform=iOS Simulator,name=iPhone 17 Pro'
```

Stop maxd afterwards with `kill %1`. Without `MAX_DATA_DIR` every test
skips instead of failing.

The fixture scripts twelve identical reply turns, because each chat send
consumes one turn and both platforms may share one maxd. The reply text
must match `E2EHarness.defaultReplyText`; override it per run with
`TEST_RUNNER_MAX_E2E_REPLY_TEXT` when using a different script.

## Shared flows stop at their first failed check

`continueAfterFailure = false` does not stop a Swift async test, so the
shared flows (`RecoverFlow`, `PermissionFlow`, `MessagePictureFlow`,
`ReplyBubblesFlow`, `ReplyGestureFlow`) and the harness steps they take check through
`check(_:_:)` and `checkEqual(_:_:_:)` in `shared/FlowCheck.swift`
instead of `XCTAssert…` (task 476). A failed check records the XCTest
failure at its own line and throws `FlowStopped`, which ends the flow and
its test there; callers write `try` (`try await` for an async flow). A
new shared flow uses the same helpers and keeps no copy of its own.

## What each test covers

Mac (`MaxMacUITests`, sources in `mac/`, shared harness in `shared/`):

- `testChatSendAndScriptedReply` — types in the composer
  (`chat-composer-field`), taps send (`composer-send`, value `idle` or `queue`), and waits for
  the scripted reply bubble.
- `testChatLaunchesInDarkMode` — launches with `-appearance dark`, which
  pins the mode for that launch over the stored settings, and reaches the
  composer. It does not screenshot-verify the palette.
- `MaxMacCommandPaletteUITests` — `⌘K` opens the palette
  (`command-palette-search`) on its recents, typing filters through
  the engine search, and `Return` opens exactly the chosen chat
  (`chat-title-<id>` on the chat column, task 856); `Esc` closes.
  Past the eight-recents cap, "Show all chats"
  (`command-palette-show-all`) lifts it in place, and a row's context
  menu renames the chat (`command-palette-rename-<id>`, editor
  `command-palette-rename-title`); delete and pin ride the same menu
  (`command-palette-delete-<id>`, `command-palette-pin-<id>`).
- `testInspectorToggleStaysAtTheTrailingEdge` — the floating panel toggle
  (`inspector-show` / `inspector-hide`) sits right of the window's midpoint
  with the panel closed and open, the panel opens and closes through it,
  and the one Settings entry (`rail-settings`) sits at the foot of the
  rail (task 534). The Settings flows below open the window from that
  rail icon (`E2EHarness.openSettings`).
- `MaxMacMascotUITests` — the large mascot (`mascot-chat-empty`) centres
  an empty chat and stays there while the inspector opens and closes,
  then moves to the chat header (`mascot-chat-header`) at the chosen
  size once a message lands; the rail mascot (`rail-avatar`) stays
  absent and the inspector shows no `inspector-status` while connected,
  in light and dark, with screenshots attached (tasks 537 and 854).
  Off the chat the rail avatar opens the avatar menu
  (`avatar-menu-soul-and-memory`, `avatar-menu-background`); Soul and
  Memory opens the inspector on its Memory segment, and ⌘I still
  toggles the panel. `avatar-menu-approvals` is absent while no
  approval waits; with one waiting it opens the inspector on its
  Approvals segment (`testAvatarMenuApprovalsOpensInspectorSegment`
  in the approvals phase below, task 854).
- `testActivityReloadsOnReappear` — opens Etkinlik, returns to Sohbet,
  opens Etkinlik again, and asserts it loads both times (refresh toolbar
  button plus the empty state or a row; a failed load shows an error line
  instead and fails the test).
- `testWaitingScheduledRunRowOpensApprovals` — taps a waiting scheduled
  run's activity row (`activity-row-approval`) and asserts the Onaylar
  panel opens on its pending section. It runs in the waiting-approval
  phase above and skips without `MAX_E2E_WAITING_APPROVAL=1`.

Mac approvals (`MaxMacApprovalUITests`; fixture
`fixtures/approvals.json`, every turn asks through the real approval
gate, so turn order does not matter). Each test starts a new chat and
turns on "Riskli işlemlerden önce sor" through the Onaylar switch
(`E2EHarness.turnOnAskFirst`); a new conversation is `full_auto`, and
an empty one made through the API would never open:

- `testApprovalAllowContinuesRun` — card shows, İzin ver, allowed text.
- `testApprovalDenyEndsRun` — card shows, Reddet, denied text, no allowed.
- `testAvatarMenuApprovalsOpensInspectorSegment` — card waits, Feed
  page, rail avatar menu's Approvals item (`avatar-menu-approvals`)
  opens the inspector on Approvals; decided from the segment
  (`approval-row-allow`) so nothing leaks (task 854).
- `testFullTextGateOpensAfterScrollingToEnd` — on the full-text fixture:
  Allow rests until the full-text sheet was scrolled to its end, Deny
  never rests (task 361).
- `testApprovalExpireEndsRunAsDenied` — nobody answers within the phase's
  30 s timeout; the card's buttons go away, denied text. This test runs
  in its own phase (30 s), while allow and deny run with 120 s; the tests
  read `MAX_APPROVAL_TIMEOUT_SECONDS` (the phase's window) and fail fast
  when allow or deny got the short one, or expire the long one.
- `testOfflineHistoryPrime` + `testOfflineHistoryStaysWritable` — chat
  fixture phase of their own: prime sends one turn and terminates, the
  script kills maxd via `<data-dir>/e2e-maxd.pid`, then the offline
  test relaunches; cached history shows under the not-reachable line
  and the existing chat's composer still takes text (typed, not sent:
  a journaled message would leak into the next phase).
- `testOfflineLiveNoticesKilledMaxd` — chat fixture phase
  of its own, one invocation: the test sends one turn, POSTs
  `offline-live-ready` to the script's one-shot signal listener on
  127.0.0.1:8772, the script kills maxd via
  `<data-dir>/e2e-maxd.pid`, and the same test watches the
  not-reachable line appear within 10 s of the signal, the reply stay
  on screen, composer still taking text.

Mac stopped screen (`MaxMacStoppedUITests`, guarded by
`MAX_E2E_STOPPED=1`):

- `testStoppedScreenTryAgainRecoversWhenMaxdStarts` — with no maxd and
  an empty data directory the launch stops on "Max is not running"
  (`engine-not-running`) with Try again; pressing it while maxd is still down
  keeps the stopped screen and the button re-enables; the test then
  POSTs `stopped-ready` to the script's signal listener, the script
  starts maxd on the same data directory, and pressing Try again in
  the same app instance opens the chat and a scripted turn
  round-trips.

Mac recover (`MaxMacRecoverUITests`; chat fixture, one
`xcodebuild` invocation in its own phase, `MAX_E2E_OFFLINE_RECOVER=1`):

- `testOfflineLiveRecoversWhenMaxdRestarts` — sends one turn, types a
  draft, POSTs `offline-recover-kill` and waits for the
  not-reachable line with the composer still writable, sends the
  draft offline and sees its "Waiting to send" caption, POSTs
  `offline-recover-restart`, and the script restarts maxd on the same
  data directory and port; within 10 s the line is gone, the caption
  leaves and the queued message's run finishes with the composer
  empty (a post maxd never accepted would keep the caption, or put
  the text back for review). The listener serves both names
  (`run_two_signal_test`); the restarted maxd reuses the local device
  token and the same store, so the watch sees the same chat come back.

Mac ideas and feed (`MaxMacIdeasUITests`, guarded by `MAX_E2E_IDEAS=1`):

- `testIdeasRefreshHideAndCompose` — one sequential flow against
  `fixtures/ideas.json`: the only idea a fresh maxd offers is the
  engine's built-in morning summary starter, and hiding it empties the
  list (a hidden starter is never offered again); a refresh whose
  scripted run errors shows the
  one-line error with Try again; the next refresh shows the batch (one
  chat idea, one schedule idea, one to hide — the engine's minimum
  batch of three); hiding one idea from its context menu (Hide)
  survives an app relaunch; clicking the chat idea opens Chat with its
  title and why in the composer, focused and not sent, and the idea
  leaves the list (the app dismisses it in maxd, which only removes it
  and keeps it from coming back); clicking the schedule idea then adds
  its title on a new line under that draft. Accepting an idea through
  `POST /v1/ideas/{id}/accept` is no longer reached from the apps; the
  engine integration tests in `engine/tests/integration/test_ideas_api.py`
  still cover it.
- `testFeedShowsEmptyState` — Akış shows its empty state. A finished
  scheduled run cannot be seeded under the scripted provider (schedules
  cannot run on it, and the schedule model has no "scripted"), so the
  feed row flow is not covered end to end.

Mac permissions (`MaxMacPermissionUITests`, guarded by
`MAX_E2E_PERMISSIONS=1`; the shared steps are in
`shared/PermissionFlow.swift`, the engine check in
`shared/PolicyAPI.swift`):

- `testTightenSendToBlock` — Settings → Permissions lists the seven policy
  rows in catalog order (`policy-row-…`); Send's menu opens from Default
  (`policy-choice-menu-send-inherit`), Block is picked
  (`policy-choice-block`), the row shows Block, `GET /v1/policy` on the
  test maxd answers `send = block` at revision 2, and the reopened menu
  shows Allow and Ask disabled with the loosening footnote
  (`policy-loosening-footnote`). Every lookup is an identifier, so the
  test runs in Turkish and in English.

Mac (`MaxMacPairingUITests`, sources in `mac/`, pairing API in
`mac/PairingAPI.swift`):

- `testPairingSheetShowsTailscaleSetupText` — opens Settings → Devices →
  Pair an iPhone and asserts the sheet shows the Tailscale setup text
  instead of a QR code (the e2e maxd has no `MAX_PUBLIC_URL`).
- `testPairAndRevokeDevice` — creates a code through the local API,
  exchanges it with URLSession as the phone does, answers Pair on the
  floating panel, and asserts the device appears in the Devices list;
  then revokes it with the confirmation and asserts it is gone, in the
  list and in `GET /v1/devices`.
- `testDontPairLeavesDeviceRevoked` — exchanges a code, answers Don't
  pair, and asserts nothing is pending and no device was created.
- `testExpiredCodeIsRefused` — creates a code, waits past its expiry,
  and asserts the exchange is refused with nothing pending. API-only.
- `testAppearanceSwitchKeepsChatWorking` — switches Appearance through
  the Settings picker (Light, Dark, System) and sends a message after
  each switch, asserting a new scripted reply lands each time.
- `testTurkishLaunchArgumentsKeepRoutingWorking` — launches in English
  and asserts the English composer, then relaunches in Turkish through
  launch arguments and asserts a message still routes to a reply.

The pairing class is guarded by `MAX_E2E_PAIRING=1` and runs in its own
phase in `run-ui-tests.sh`, against a fresh maxd started with
`MAX_PAIRING_CODE_SECONDS=10` and `MAX_PAIRING_CONFIRM_SECONDS=30`
(test mode only, engine patch 94): the short windows keep the
expired-code flow to seconds. The tests read the same values from the
test process environment (`TEST_RUNNER_MAX_PAIRING_CODE_SECONDS` and
`TEST_RUNNER_MAX_PAIRING_CONFIRM_SECONDS`), defaulting to 10 and 30.

Mac engine settings (`MaxMacEngineSettingsUITests`, in its own file in `mac/`,
guarded by `MAX_E2E_PAIRING=1` as well):

- `testEngineSettingsDraftStates` — Settings → Devices → Pair an iPhone shows
the Tailscale setup text (`pairing-needs-tailscale`); Settings → Engine shows
the address and port fields (`engine-public-url`, `engine-tailnet-port`);
the port 443 shows its reason (`engine-draft-problem`) and keeps Save off; a
valid `ts.net` address and a free port turn Save on; Revert
(`engine-revert`) turns it off again. Nothing is saved: the engine stops after
`PUT /v1/settings` and the script does not start the phase's maxd again, so the
restart itself is covered by the engine's own tests, not here.

iOS (`MaxIOSUITests`, sources in `ios/`):

- `testChatSendAndScriptedReply` — the same chat flow in the Simulator.
- `testChatLaunchesInDarkMode` — the same dark launch. This pins the app's
  appearance choice; it does not change the simulator's appearance.

iOS approvals (`MaxIOSApprovalUITests`): the same allow, deny,
expire flows as the Mac class. Offline is Mac-only.

iOS recover (`MaxIOSRecoverUITests`): the same kill and
restart flow as the Mac recover class, on the Simulator, in its own
phase (`MAX_E2E_OFFLINE_RECOVER=1`). The iOS watch polls only in the
foreground, so the test never backgrounds the app; the test runner is a
host process, so its signal POSTs to 127.0.0.1:8772 reach the same
listener as the Mac test's.

iOS permissions (`MaxIOSPermissionUITests`, guarded by
`MAX_E2E_PERMISSIONS=1`): the same steps as the Mac class, reached through
Settings → Permissions from the drawer (`settings-row-permissions`).

iOS problem report (`MaxIOSReportUITests`): Settings → Report a
problem (`settings-row-report-problem`, the entry XCUITest can reach —
it cannot shake), type a unique note through the shared
`NoteTyping.typeNote` helper (`shared/NoteTyping.swift`, which reads the
field back until it holds the note; agreed with the Mac report test),
Send, and the shared `ReportStore` helper (`shared/ReportStore.swift`)
polls the test maxd's `maxd.sqlite3` until the `problem_reports` table
holds that note. No guard: it runs in the shared chat phase and the
unique note keeps it independent.

iOS ideas and feed (`MaxIOSIdeasUITests`, guarded by `MAX_E2E_IDEAS=1`):
the same two tests as Mac, with iOS differences — Hide is in a row's
long-press menu, a tapped idea opens the chat, destinations open through
the drawer's rows, and hide persistence is checked by leaving and
returning to Ideas (the screen reloads on appear).

All tests launch in Turkish (`-AppleLanguages (tr)`, `-AppleLocale
tr_TR`) and find every control by its accessibility identifier, never by
a localized label (`E2EHarness.ID` lists them with the file that sets
each one). Text lookups are left only for what the scripted provider and
the fixtures write: replies, idea titles and the approval's control and
site. The Mac launch also
passes `-onboardingDismissed YES` so the first-launch window stays closed,
and `-ApplePersistenceIgnoreState YES` so macOS restores no window of an
earlier launch; every launch then fails unless the main window is the only
one (`E2EHarness.assertOnlyMainWindow`).

Image attachment (`MaxMacAttachmentUITests` and
`MaxIOSAttachmentUITests`, shared flow in `shared/AttachmentFlow.swift`,
seeding in `shared/AttachmentAPI.swift`, guarded by
`MAX_E2E_ATTACHMENTS=1`, task 574): the test seeds a chat through the API
as an app sends one — create the conversation, `PUT` a PNG to
`/v1/attachments/{id}`, `POST` the message with `attachment_ids` — then
launches onto that chat, asserts the bubble's picture
(`chat-message-picture`, drawn once: no `chat-message-image` beside it)
and the composer's attach button (`chat-composer-attach`); the pictures
phase opens and closes the same shared viewer. Seeding consumes one scripted turn and leaves a chat behind,
so the phase needs a fresh maxd on the chat fixture per platform;
`run-ui-tests.sh` arranges that (the `mac-attachments` and
`ios-attachments` phases, after bubbles). By hand: start maxd with
`fixtures/chat-reply.json`, pass
`TEST_RUNNER_MAX_DATA_DIR` and `TEST_RUNNER_MAX_E2E_ATTACHMENTS=1`, with
`-only-testing:MaxMacUITests/MaxMacAttachmentUITests` (or the iOS class).

## Known limits

- The waiting-approval test is guarded by `MAX_E2E_WAITING_APPROVAL=1`
  (pass `TEST_RUNNER_MAX_E2E_WAITING_APPROVAL=1`); `run-ui-tests.sh`
  arranges that state in its waiting-approval phase. By hand, the seed
  is a one-off `ask_risky` schedule that names `provider: "scripted"`
  explicitly — a create body that omits the provider is refused while
  maxd runs the scripted provider, because a schedule left to follow
  settings could never run there. The row the test taps is matched by
  accessibility identifier, never by its waiting detail text.
- The ideas tests are guarded by `MAX_E2E_IDEAS=1`
  (`TEST_RUNNER_MAX_E2E_IDEAS=1`) and need a fresh maxd running
  `fixtures/ideas.json`; `run-ui-tests.sh` arranges that per platform.
  To run one by hand, start maxd with that fixture and pass both
  `TEST_RUNNER_MAX_DATA_DIR` and `TEST_RUNNER_MAX_E2E_IDEAS=1`, with
  `-only-testing:MaxMacUITests/MaxMacIdeasUITests` (or the iOS class).
  Accepting the schedule idea fails under the scripted provider (503:
  it cannot run schedules), which the tests assert as the failure path;
  the success path is covered at the API level by the engine integration
  tests with a real provider configured.
- A new conversation is `full_auto`, so an approval flow must first turn
  on the ask-first switch; otherwise a risky step never asks and the flow
  waits in vain. The approval classes tap the switch in a new chat, which
  creates the conversation and sets `ask_risky` before the send.
- The offline flow covers the relaunch path: maxd dying under a running
  app shows no live banner today, so the phase kills maxd between the
  prime and offline tests and relaunches onto the cached history.
- The live-offline test runs in one `xcodebuild` invocation with an
  HTTP signal: the XCUITest session ends the app when the invocation
  ends, so a second invocation cannot attach to the
  primed app. The test POSTs `offline-live-ready` to the script's
  one-shot listener on 127.0.0.1:8772 once the chat is idle; the
  listener writes the signal file `run-ui-tests.sh` waits for
  (failing the phase if the test exits first or never signals), kills
  maxd through the pid file, and the same test asserts the line within
  10 s of the signal. The shared helper is `run_signalled_test`; the
  stopped phase uses the same pattern, with an on-signal
  command that starts maxd on the phase's data directory instead of
  killing it. The recover tests need two signals in one
  run, so the listener serves one POST per expected name and
  `run_two_signal_test` runs the kill on the first and the restart on
  the second; the one-signal helper keeps its signature and behaviour.
- Dark mode is asserted by launch only, not by screenshot.
- On the Mac, the first pending approval also triggers the system
  notification-permission prompt; the waiting-approval test may need that
  prompt answered (or pre-granted) on a fresh machine.
- The reply assertion matches any element whose label contains the reply
  text, so a sidebar preview of the same reply also satisfies it. A stale
  cached history containing the identical reply text could satisfy it too;
  use a fresh data directory (as above) to avoid that.

### Matched chat cadence (task 600)

On an isolated test Mac, run `MAX_UI_CADENCE_ONLY=1 apps/scripts/run-ui-tests.sh`
(both platforms; add `mac` or `ios` for one). The optional phase starts its own
scripted maxd; no signed-in model or page navigation is run. Read
`cadence-results/chat-cadence-{mac,ios}.json` in the UI test artifact directory.
Only the bounded JSON attachment is exported on success, not the result bundle.
Failed runs retain the existing failure evidence. No metric is written into the repo.

For each of short reply, browser work and approval, time starts just before the
Send control is pressed and ends when the corresponding UI feedback is visible.
The times include UI automation observation overhead. Counts are visible owner
and assistant bubbles plus the instrumented typing, browser and approval rows.
The approval phase measures a specific older row before and after the test engine
resolves the approval; a lost anchor is recorded rather than scrolled back into view.
These are baseline observations, not latency or scroll-improvement thresholds.

## Reply timing baseline (Task 600, opt-in)

Use a disposable Mac runner and a fixed iPhone simulator; do **not** run this
measurement on a personal Mac or a production Max instance. On the baseline
checkout, regenerate the Xcode project as usual and run in separate Mac and
iPhone jobs, or one after the other:

```sh
MAX_E2E_REPLY_TIMING=1 apps/scripts/run-ui-tests.sh mac
MAX_UI_TEST_SIMULATOR=<fixed-iPhone-simulator-UDID> MAX_E2E_REPLY_TIMING=1 \
  apps/scripts/run-ui-tests.sh ios
```

This builds both test bundles from the existing product, runs only the baseline
phases, then keeps the JSON attachments under
`UI_TEST_ARTIFACTS_DIR/reply-timing-measurements` (or
`MAX_REPLY_TIMING_OUTPUT_DIR`). It prints the same JSON as `REPLY_TIMING`
lines in the job log. Use a fresh artifact directory for each run. Each platform
writes 24 samples: short reply, approval Allow, simulated browser work, and
untouched long-reply control; three repetitions each while following the bottom
and while reading an older row. The seeded history consumes no scripted turns:
each measured conversation has the same 12 seeded message pairs, with
identifiers differing only to distinguish those fixture rows. The simulated
browser case includes a two-second scripted hold, does not navigate a real
page, and does not establish that the real live preview works.

Keep Reduce Motion off, standard type size, and Mac window geometry fixed for
the normal run. The captures use the existing Turkish UI harness and report
the actual viewport/window size and Reduce Motion setting. Use the same
destination/geometry/type size for variants. For the one control sample per
platform, turn on Reduce Motion on the disposable runner, choose a new output
directory, and add `MAX_REPLY_TIMING_REDUCE_MOTION_CONTROL=1`. That mode
expects Reduce Motion to actually be on and runs only the long-reply control.
`MAX_REPLY_TIMING_CASE=short|approval|browser|long` selects one case for a
follow-up run without rebuilding any product behavior.

Timestamps are monotonic milliseconds relative to invoking Send. The terminal
engine poll measures when the reply is observable in the test store; XCTest
appearance measures accessibility-tree materialization, not a CoreAnimation
frame. Viewport visibility is separate. Unobserved timestamps are absent, not
zero. Report the maximum interval between UI samples because the runner can
coalesce fast changes. Each tick reads one accessibility snapshot so a live
message or approval insertion cannot invalidate an indexed element between
its label and frame reads. Report unavailable snapshot/viewport ticks and
empty transcript ticks separately; neither proves a reading anchor moved.
Compare baselines only when their sampling method matches. The fixtures have no separate textual acknowledgment;
report it as absent, and count the browser status and approval separately.
Anchor shift is the older fixture row's change in screen points; disappearance
is a separate result, not a zero shift. A deliberate jump to finish an approval
or inspect censored offscreen content is recorded as such and is not an
involuntary scroll. Approval click time is separate from the card's appearance.
No speed threshold or product behavior is changed by the measurement.
