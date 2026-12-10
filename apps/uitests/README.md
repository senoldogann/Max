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

It starts a throwaway maxd with the chat fixture, runs the Mac suite and
then the iOS suite on the newest available iPhone simulator, and stops maxd.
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

iOS (`MaxIOSUITests`, sources in `ios/`):

- `testChatSendAndScriptedReply` — the same chat flow in the Simulator.
- `testChatLaunchesInDarkMode` — the same dark launch. This pins the app's
  appearance choice; it does not change the simulator's appearance.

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
  otherwise a risky step never asks and the flow waits in vain.
- Dark mode is asserted by launch only, not by screenshot.
- On the Mac, the first pending approval also triggers the system
  notification-permission prompt; the waiting-approval test may need that
  prompt answered (or pre-granted) on a fresh machine.
- The reply assertion matches any element whose label contains the reply
  text, so a sidebar preview of the same reply also satisfies it. A stale
  cached history containing the identical reply text could satisfy it too;
  use a fresh data directory (as above) to avoid that.
