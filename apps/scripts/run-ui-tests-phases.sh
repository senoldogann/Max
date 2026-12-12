# The Mac and iOS phases run-ui-tests.sh dispatches to, split out so
# each file stays under the size rule. Sourced by run-ui-tests.sh
# after its helpers; the phases use its variables and functions
# (apps_dir, data_dir, ui_test, run_signalled_test, and friends).

kill_live_maxd() {
  kill "$(cat "$data_dir/e2e-maxd.pid")"
  wait "$maxd_script" 2>/dev/null || true
  maxd_script=""
}

# The chat phase: the full Mac suite against one chat-fixture maxd;
# guarded tests for other fixtures skip here.
mac_chat() {
  ui_test MaxMac 'platform=macOS'
}

# The approvals fixture, where every turn asks. Allow and deny act on the
# card, so they get a long window: on a slow runner the card can appear
# near the end of a short one and the click then lands after expiry (task
# 114: the iOS allow click landed 13 s after the send, past the 12 s
# window). Only the expire test runs with the short 12 s window, on a
# fresh maxd, so a long window there fails its test instead of hiding an
# expiry regression.
mac_approvals_act() {
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testApprovalAllowContinuesRun \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testApprovalDenyEndsRun \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testSendWhileReplyWaitsAndShowsBothRepliesInOrder
}

mac_approvals_expire() {
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testApprovalExpireEndsRunAsDenied
}

# The ideas phase (task 104): a fresh ideas-fixture maxd, because the
# fixture's scripted turns are consumed in order and taking or hiding an
# idea mutates the open ideas.
mac_ideas() {
  TEST_RUNNER_MAX_E2E_IDEAS=1
  export TEST_RUNNER_MAX_E2E_IDEAS
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacIdeasUITests
  unset TEST_RUNNER_MAX_E2E_IDEAS
}

# The permissions phase (task 161): the policy is engine state, so the
# test needs a fresh maxd whose revision is 1; it tightens Send to Block
# and reads the engine's own answer.
mac_permissions() {
  TEST_RUNNER_MAX_E2E_PERMISSIONS=1
  export TEST_RUNNER_MAX_E2E_PERMISSIONS
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacPermissionUITests
  unset TEST_RUNNER_MAX_E2E_PERMISSIONS
}

# The pairing phase (task 103): codes are one-time and the flows change
# device state, so it cannot share the chat phase's maxd.
mac_pairing() {
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacPairingUITests
}

# The offline phase (task 102, Mac only): prime the cached history
# against the live maxd, kill maxd here -- the Mac test runner may not be
# allowed to signal another process -- then relaunch onto the read-only
# cache.
mac_offline() {
  TEST_RUNNER_MAX_E2E_OFFLINE_PRIME=1
  export TEST_RUNNER_MAX_E2E_OFFLINE_PRIME
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testOfflineHistoryPrime
  unset TEST_RUNNER_MAX_E2E_OFFLINE_PRIME
  kill "$(cat "$data_dir/e2e-maxd.pid")"
  wait "$maxd_script" 2>/dev/null || true
  maxd_script=""
  TEST_RUNNER_MAX_E2E_OFFLINE=1
  export TEST_RUNNER_MAX_E2E_OFFLINE
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testOfflineHistoryIsReadOnly
  unset TEST_RUNNER_MAX_E2E_OFFLINE
}

# The live-offline phase (task 111, Mac only): one test, one xcodebuild
# invocation. The test sends one turn against the live maxd, POSTs
# offline-live-ready to the listener, and this script kills maxd while the
# same test watches the not-reachable line appear within 10 s.
mac_offline_live() {
  TEST_RUNNER_MAX_E2E_OFFLINE_LIVE=1
  export TEST_RUNNER_MAX_E2E_OFFLINE_LIVE
  run_signalled_test "offline-live-ready" \
    "MaxMacUITests/MaxMacApprovalUITests/testOfflineLiveNoticesKilledMaxd" \
    kill_live_maxd
  unset TEST_RUNNER_MAX_E2E_OFFLINE_LIVE
}

# Restart the e2e maxd this phase started, on the same data directory and
# ports: the restarted maxd reuses the local device token and the same
# store, so the app sees the same chat come back live with its history. The
# ready file is truncated first: it still holds the first start's line, and
# start_maxd_on's own truncation happens in the background child, so the
# wait could otherwise return before the restarted maxd is ready.
start_live_maxd() {
  : > "$ready_file"
  start_maxd_on "$phase_fixture"
}

# The recover phases (task 116): one test per platform, one xcodebuild
# invocation each, on the chat fixture. The test sends one turn, types an
# unsent draft, signals the kill, waits for the not-reachable line, signals
# again, and the script restarts maxd on the same data directory and port;
# the test then asserts within 10 s that the line is gone, the composer is
# enabled, the draft is kept, and sending it round-trips. The iOS test
# runner is a host process, so its POST reaches the same listener.
mac_recover() {
  TEST_RUNNER_MAX_E2E_OFFLINE_RECOVER=1
  export TEST_RUNNER_MAX_E2E_OFFLINE_RECOVER
  run_two_signal_test "offline-recover-kill" kill_live_maxd \
    "offline-recover-restart" start_live_maxd \
    MaxMac 'platform=macOS' \
    "MaxMacUITests/MaxMacRecoverUITests/testOfflineLiveRecoversWhenMaxdRestarts"
  unset TEST_RUNNER_MAX_E2E_OFFLINE_RECOVER
}

ios_recover() {
  TEST_RUNNER_MAX_E2E_OFFLINE_RECOVER=1
  export TEST_RUNNER_MAX_E2E_OFFLINE_RECOVER
  run_two_signal_test "offline-recover-kill" kill_live_maxd \
    "offline-recover-restart" start_live_maxd \
    MaxIOS "$ios_destination" \
    "MaxIOSUITests/MaxIOSRecoverUITests/testOfflineLiveRecoversWhenMaxdRestarts"
  unset TEST_RUNNER_MAX_E2E_OFFLINE_RECOVER
}

# Start the e2e maxd on the data directory the stopped phase already
# created, so the token file lands where the running app looks.
start_stopped_maxd() {
  start_maxd_on "$apps_dir/uitests/fixtures/chat-reply.json"
}

# The stopped phase (task 112, Mac only, last): no maxd at all first, so
# it cannot use run_phase. The ports must be free -- a foreign maxd is
# never killed, the phase refuses -- and the data directory starts empty,
# so the app has no token and stops on the not-running screen. The test
# presses Try again while maxd is down, signals, and this script starts
# maxd on that same directory so the test can press Try again again in
# the same app instance and recover.
mac_stopped() {
  if port_in_use "$MAX_PORT" || port_in_use "$MAX_TAILNET_PORT"; then
    echo "refusing the stopped phase: something already listens on 127.0.0.1:$MAX_PORT/$MAX_TAILNET_PORT" >&2
    echo "stop the running maxd first; the phase never kills a maxd it did not start" >&2
    exit 1
  fi
  data_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-ui.XXXXXX")
  ready_file="$data_dir.ready"
  TEST_RUNNER_MAX_DATA_DIR="$data_dir"
  export TEST_RUNNER_MAX_DATA_DIR
  TEST_RUNNER_MAX_E2E_STOPPED=1
  export TEST_RUNNER_MAX_E2E_STOPPED
  run_signalled_test "stopped-ready" \
    "MaxMacUITests/MaxMacStoppedUITests/testStoppedScreenTryAgainRecoversWhenMaxdStarts" \
    start_stopped_maxd
  unset TEST_RUNNER_MAX_E2E_STOPPED
  stop_maxd
}

# The chat phase: the full iOS suite against one chat-fixture maxd.
ios_chat() {
  ui_test MaxIOS "$ios_destination"
}

ios_approvals_act() {
  ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSApprovalUITests/testApprovalAllowContinuesRun \
    -only-testing:MaxIOSUITests/MaxIOSApprovalUITests/testApprovalDenyEndsRun
}

ios_approvals_expire() {
  ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSApprovalUITests/testApprovalExpireEndsRunAsDenied
}

ios_ideas() {
  TEST_RUNNER_MAX_E2E_IDEAS=1
  export TEST_RUNNER_MAX_E2E_IDEAS
  ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSIdeasUITests
  unset TEST_RUNNER_MAX_E2E_IDEAS
}

# The permissions phase on the Simulator (task 161), on its own fresh maxd.
ios_permissions() {
  TEST_RUNNER_MAX_E2E_PERMISSIONS=1
  export TEST_RUNNER_MAX_E2E_PERMISSIONS
  ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSPermissionUITests
  unset TEST_RUNNER_MAX_E2E_PERMISSIONS
}
