# UI tests (XCUITest)

End-to-end flows that drive the real Mac and iOS apps against a real local
maxd whose provider is the scripted one (`MAX_PROVIDER=scripted` behind
`MAX_TEST_MODE=1`, task 91 slice 1). No pairing and no Keychain: the app
under test gets `MAX_DATA_DIR` through `XCUIApplication.launchEnvironment`
and reads the local device token file from there. The iOS Simulator shares
the Mac's loopback and filesystem, so the same path works there; a device
build has no token path and shows the pairing screen instead.

## Run locally

From the repository root, after `xcodegen generate` in `apps/`:

```sh
apps/scripts/run-ui-tests.sh
```

It runs phases, each with a fresh throwaway maxd (scripted turns are
consumed sequentially): the chat fixture with both full suites, the
approvals fixture with the approval class per platform
(`MAX_E2E_APPROVALS=1`, `MAX_APPROVAL_TIMEOUT_SECONDS=12`), and finally
the Mac offline phase: a prime test (`MAX_E2E_OFFLINE_PRIME=1`) caches
the history, the script kills maxd through the pid file `e2e-maxd.sh`
writes in the data directory (the Mac test runner may not be allowed to
signal another process), and the read-only test (`MAX_E2E_OFFLINE=1`)
relaunches onto the cache.
CI runs the same script. The Mac suite needs Automation Mode; on a personal
Mac the first run asks for the owner's password.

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

The fixture scripts eight identical reply turns, because each chat send
consumes one turn and both platforms may share one maxd. The reply text
must match `E2EHarness.defaultReplyText`; override it per run with
`TEST_RUNNER_MAX_E2E_REPLY_TEXT` when using a different script.

## What each test covers

Mac (`MaxMacUITests`, sources in `mac/`, shared harness in `shared/`):

- `testChatSendAndScriptedReply` — types in the composer (Turkish label
  "Mesaj Gönder"), taps "Gönder", and waits for the scripted reply bubble.
- `testChatLaunchesInDarkMode` — launches with `-appearance dark`, the
  app's own appearance choice, and reaches the composer. It does not
  screenshot-verify the palette.
- `testActivityReloadsOnReappear` — opens Etkinlik, returns to Ana sohbet,
  opens Etkinlik again, and asserts it loads both times (refresh toolbar
  button plus the empty state or a row; a failed load shows an error line
  instead and fails the test).
- `testWaitingScheduledRunRowOpensApprovals` — taps a waiting scheduled
  run's activity row and asserts the Onaylar panel opens on its pending
  section. Guarded, see below.

Mac approvals (`MaxMacApprovalUITests`, task 102; fixture
`fixtures/approvals.json`, every turn asks through the real approval
gate, so turn order does not matter). Each test first creates a
conversation through the API and PATCHes it to `approval_mode ask_risky`
(a new conversation is `full_auto`); the app opens it as the newest chat:

- `testApprovalAllowContinuesRun` — card shows, İzin ver, allowed text.
- `testApprovalDenyEndsRun` — card shows, Reddet, denied text, no allowed.
- `testApprovalExpireEndsRunAsDenied` — nobody answers within the phase's
  12 s timeout; the card's buttons go away, denied text.
- `testOfflineHistoryPrime` + `testOfflineHistoryIsReadOnly` — chat
  fixture phase of their own: prime sends one turn and terminates, the
  script kills maxd via `<data-dir>/e2e-maxd.pid`, then the read-only
  test relaunches; cached history shows under the not-reachable line,
  composer disabled.

iOS (`MaxIOSUITests`, sources in `ios/`):

- `testChatSendAndScriptedReply` — the same chat flow in the Simulator.
- `testChatLaunchesInDarkMode` — the same dark launch. This pins the app's
  appearance choice; it does not change the simulator's appearance.

iOS approvals (`MaxIOSApprovalUITests`, task 102): the same allow, deny,
expire flows as the Mac class. Offline is Mac-only.

All tests launch in Turkish (`-AppleLanguages (tr)`, `-AppleLocale
tr_TR`) and look for the shipped Turkish labels. The Mac launch also
passes `-onboardingDismissed YES` so the first-launch window stays closed.

## Known limits

- These tests were written on Linux and have not run under Xcode yet; the
  first Mac/CI run is the proof. CI wiring (`apps.yml`) is a separate
  slice, after the targets run green on a Mac.
- The waiting-approval test is guarded by `MAX_E2E_WAITING_APPROVAL=1`
  (pass `TEST_RUNNER_MAX_E2E_WAITING_APPROVAL=1`). Seeding a scheduled run
  that waits on an approval needs engine support that does not exist yet,
  so the test skips unless the runner arranged that state itself. The row
  it taps is matched by the engine's English waiting detail ("Waiting for
  your approval: …"), which is not localized.
- A new conversation is `full_auto`, so an approval flow must first set
  `approval_mode` to `ask_risky` with `PATCH /v1/conversations/{id}`;
  otherwise a risky step never asks and the flow waits in vain. The
  approval classes do this through the API before launching the app.
- The offline flow covers the relaunch path: maxd dying under a running
  app shows no live banner today, so the phase kills maxd between the
  prime and read-only tests and relaunches onto the cached history.
- Dark mode is asserted by launch only, not by screenshot.
- On the Mac, the first pending approval also triggers the system
  notification-permission prompt; the waiting-approval test may need that
  prompt answered (or pre-granted) on a fresh machine.
- The reply assertion matches any element whose label contains the reply
  text, so a sidebar preview of the same reply also satisfies it. A stale
  cached history containing the identical reply text could satisfy it too;
  use a fresh data directory (as above) to avoid that.
