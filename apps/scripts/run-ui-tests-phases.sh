# The Mac and iOS phases run-ui-tests.sh dispatches to, with the signal
# helpers they use, split out so each file stays under the size rule.
# Sourced by run-ui-tests.sh after its helpers and the phase recorder; the
# phases use its variables and functions (apps_dir, data_dir, ui_test,
# run_phase, record_phase, and friends).

# await_signal <name>: wait for the signal file the listener writes for
# <name>. A test that exits before signalling, or never signals in time,
# fails the phase here instead of passing without the scripted step. The
# limit grows with the retry budget: a refused Simulator launch costs up to
# about a minute each, and the retries run inside this wait.
await_signal() {
  signal_file="$data_dir/$1"
  signal_seconds=$((240 + (launch_attempts - 1) * (120 + launch_wait_seconds)))
  signal_deadline=$(($(date +%s) + signal_seconds))
  while [ ! -e "$signal_file" ]; do
    if ! kill -0 "$signalled_test" 2>/dev/null; then
      wait "$signalled_test" || true
      # Ended, so the phase's cleanup has no test process left to stop.
      signalled_test=""
      stop_signal_listener
      echo "signalled test exited before signalling $1" >&2
      exit 1
    fi
    if [ "$(date +%s)" -ge "$signal_deadline" ]; then
      # The test run's own process first, then the job it was started in: a
      # kill of the job alone leaves xcodebuild running.
      stop_test_process
      kill "$signalled_test" 2>/dev/null || true
      stop_signal_listener
      echo "signalled test did not signal $1 after $signal_seconds s" >&2
      exit 1
    fi
    sleep 0.5
  done
}

# start_signalled_test <scheme> <destination> <only-testing>: run one
# XCUITest in the background for the signal helpers; sets signalled_test.
start_signalled_test() {
  ui_test "$1" "$2" -only-testing:"$3" &
  signalled_test=$!
}

# Wait for the signalled test, then stop its listener. A failing test stops
# the script with its status (set -e).
finish_signalled_test() {
  wait "$signalled_test"
  signalled_test=""
  stop_signal_listener
}

# run_signalled_test <signal-name> <only-testing> <on-signal command...>:
# run one Mac XCUITest in the background, wait for the signal file, run
# the on-signal command (kill or start maxd), then wait for the test.
run_signalled_test() {
  signal_name=$1
  only_testing=$2
  shift 2
  start_signal_listener "$signal_name"
  start_signalled_test MaxMac 'platform=macOS' "$only_testing"
  await_signal "$signal_name"
  "$@"
  finish_signalled_test
}

# run_two_signal_test <signal1> <command1> <signal2> <command2> <scheme>
# <destination> <only-testing>: two signals in one test run. The listener
# serves both names; each signal's command runs when it arrives, then the
# test is waited for. The recover phases kill maxd on the first
# signal and restart it on the second, in one xcodebuild invocation: a
# second invocation cannot rejoin the app.
run_two_signal_test() {
  signal1=$1
  command1=$2
  signal2=$3
  command2=$4
  scheme=$5
  destination=$6
  only_testing=$7
  start_signal_listener "$signal1" "$signal2"
  start_signalled_test "$scheme" "$destination" "$only_testing"
  await_signal "$signal1"
  "$command1"
  await_signal "$signal2"
  "$command2"
  finish_signalled_test
}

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
# near the end of a short one, and the click can land after a 12 s window.
# Only the expire test runs with a short window, on a fresh maxd, so a long
# window there fails its test instead of hiding an expiry regression. That
# window is 30 s: the test must see the card's buttons before they go, and
# on a slow runner the look for them can start more than 12 s after the
# send.
mac_approvals_act() {
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testApprovalAllowContinuesRun \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testApprovalDenyEndsRun \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testSendWhileReplyWaitsAndShowsBothRepliesInOrder \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testAvatarMenuApprovalsOpensInspectorSegment \
    -only-testing:MaxMacUITests/MaxMacMenuBarUITests
}

mac_full_text_approvals() {
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testFullTextGateOpensAfterScrollingToEnd
}

mac_approvals_expire() {
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testApprovalExpireEndsRunAsDenied
}

# The waiting-approval phase: seed a one-off ask_risky schedule on this
# phase's approvals-fixture maxd and wait until its run is pending on an
# approval, then run the one test that taps its activity row. The phase
# runs with the longest approval window (600 s): the approval is created
# before the test launches, so the window must cover the launch too.
mac_waiting_approval() {
  seed_waiting_scheduled_run
  TEST_RUNNER_MAX_E2E_WAITING_APPROVAL=1
  export TEST_RUNNER_MAX_E2E_WAITING_APPROVAL
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacUITests/testWaitingScheduledRunRowOpensApprovals
  unset TEST_RUNNER_MAX_E2E_WAITING_APPROVAL
}

# The ideas phase: a fresh ideas-fixture maxd, because the
# fixture's scripted turns are consumed in order and taking or hiding an
# idea mutates the open ideas.
mac_ideas() {
  TEST_RUNNER_MAX_E2E_IDEAS=1
  export TEST_RUNNER_MAX_E2E_IDEAS
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacIdeasUITests
  unset TEST_RUNNER_MAX_E2E_IDEAS
}

# The bubbles phase: a fresh long-reply-fixture maxd, because the
# fixture's one scripted turn is a three-paragraph reply and the test
# counts its part bubbles (task 575).
mac_bubbles() {
  TEST_RUNNER_MAX_E2E_BUBBLES=1
  export TEST_RUNNER_MAX_E2E_BUBBLES
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacBubblesUITests
  unset TEST_RUNNER_MAX_E2E_BUBBLES
}

# The attachments phase: a fresh chat-fixture maxd, because
# seeding the image message consumes one scripted turn and leaves a
# chat behind (task 574).
mac_attachments() {
  TEST_RUNNER_MAX_E2E_ATTACHMENTS=1
  export TEST_RUNNER_MAX_E2E_ATTACHMENTS
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacAttachmentUITests
  unset TEST_RUNNER_MAX_E2E_ATTACHMENTS
}

# The pictures phase: a fresh chat-fixture maxd, because the test
# seeds a chat carrying a picture over the API and that consumes a
# scripted turn (task 623).
mac_pictures() {
  TEST_RUNNER_MAX_E2E_PICTURES=1
  export TEST_RUNNER_MAX_E2E_PICTURES
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacPictureUITests
  unset TEST_RUNNER_MAX_E2E_PICTURES
}

mac_scheduled_chip() {
  TEST_RUNNER_MAX_E2E_SCHEDULED_CHIP=1 ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacUITests/testScheduledChip
}

# The permissions phase: the policy is engine state, so the
# test needs a fresh maxd whose revision is 1; it tightens Send to Block
# and reads the engine's own answer.
mac_permissions() {
  TEST_RUNNER_MAX_E2E_PERMISSIONS=1
  export TEST_RUNNER_MAX_E2E_PERMISSIONS
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacPermissionUITests
  unset TEST_RUNNER_MAX_E2E_PERMISSIONS
}

# The pairing phase: codes are one-time and the flows change
# device state, so it cannot share the chat phase's maxd.
mac_pairing() {
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacPairingUITests
}

# The offline phase: prime the cached history
# against the live maxd, kill maxd here -- the Mac test runner may not be
# allowed to signal another process -- then relaunch onto the cache,
# where the existing chat's composer stays writable.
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
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testOfflineHistoryStaysWritable \
    -only-testing:MaxMacUITests/MaxMacRedesign9UITests/testOfflineRetryKeepsCachedChat
  unset TEST_RUNNER_MAX_E2E_OFFLINE
}

# The live-offline phase: one test, one xcodebuild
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

# The recover phases: one test per platform, one xcodebuild
# invocation each, on the chat fixture. The test sends one turn, types a
# draft, signals the kill, waits for the not-reachable line, sends the
# draft offline and sees it waiting to go out, signals again, and the
# script restarts maxd on the same data directory and port; the test then
# asserts within 10 s that the line is gone and the queued message went
# out. The iOS test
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

# The stopped phase: no maxd at all first, so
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

ios_full_text_approvals() {
  ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSApprovalUITests/testFullTextGateOpensAfterScrollingToEnd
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

# The bubbles phase on the Simulator, on its own fresh maxd.
ios_bubbles() {
  TEST_RUNNER_MAX_E2E_BUBBLES=1
  export TEST_RUNNER_MAX_E2E_BUBBLES
  ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSBubblesUITests
  unset TEST_RUNNER_MAX_E2E_BUBBLES
}

# The attachments phase on the Simulator, on its own fresh maxd.
ios_attachments() {
  TEST_RUNNER_MAX_E2E_ATTACHMENTS=1
  export TEST_RUNNER_MAX_E2E_ATTACHMENTS
  ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSAttachmentUITests
  unset TEST_RUNNER_MAX_E2E_ATTACHMENTS
}

# The pictures phase on the Simulator, on its own fresh maxd.
ios_pictures() {
  TEST_RUNNER_MAX_E2E_PICTURES=1
  export TEST_RUNNER_MAX_E2E_PICTURES
  ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSPictureUITests
  unset TEST_RUNNER_MAX_E2E_PICTURES
}

ios_scheduled_chip() {
  TEST_RUNNER_MAX_E2E_SCHEDULED_CHIP=1 ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSUITests/testScheduledChip
}

# The permissions phase on the Simulator, on its own fresh maxd.
ios_permissions() {
  TEST_RUNNER_MAX_E2E_PERMISSIONS=1
  export TEST_RUNNER_MAX_E2E_PERMISSIONS
  ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSPermissionUITests
  unset TEST_RUNNER_MAX_E2E_PERMISSIONS
}

# One isolated scripted XCUITest; only its bounded numeric attachment is retained
# on success, never the successful run's raw logs or result bundle.
run_cadence() {
  TEST_RUNNER_MAX_E2E_CADENCE=1
  export TEST_RUNNER_MAX_E2E_CADENCE
  ui_test "$1" "$2" "-only-testing:${1}UITests/ChatCadenceUITests"

  cadence_exports=$(mktemp -d "$phase_artifacts/cadence.XXXXXX")
  for bundle in "$phase_artifacts"/run.*/result.xcresult; do
    [ -d "$bundle" ] || continue
    export_dir=$(mktemp -d "$cadence_exports/run.XXXXXX")
    xcrun xcresulttool export attachments --path "$bundle" --output-path "$export_dir" ||
      echo "could not export this test attempt's attachments" >&2
  done
  python3 "$apps_dir/scripts/export-chat-cadence.py" "$cadence_exports" \
    "$(artifacts_root_dir)/cadence-results" "$3"
}

# The Mac phases, in order. Each one is recorded; none stops the others.
# Every phase needs the Mac build, so a failed build leaves them not run.
MAC_PHASE_COUNT=18
run_mac_phases() {
  chat="$apps_dir/uitests/fixtures/chat-reply.json"
  run_recorded_phase "$phase_results" "" mac-build build_mac
  blocker=$(failed_step "$phase_results" mac-build)
  if [ "${MAX_UI_CADENCE_ONLY:-0}" = "1" ]; then
    MAC_PHASE_COUNT=2
    rm -f "$(artifacts_root_dir)/cadence-results/chat-cadence-mac.json"
    run_recorded_phase "$phase_results" "$blocker" mac-cadence \
      run_phase "$apps_dir/uitests/fixtures/chat-cadence.json" run_cadence MaxMac 'platform=macOS' mac
    return
  fi
  run_recorded_phase "$phase_results" "$blocker" mac-chat run_phase "$chat" mac_chat
  run_recorded_phase "$phase_results" "$blocker" mac-approvals-act run_approvals 120 mac_approvals_act
  run_recorded_phase "$phase_results" "$blocker" mac-approvals-expire run_approvals 30 mac_approvals_expire
  run_recorded_phase "$phase_results" "$blocker" mac-full-text-approvals run_full_text_approvals mac_full_text_approvals
  run_recorded_phase "$phase_results" "$blocker" mac-waiting-approval run_approvals 600 mac_waiting_approval
  run_recorded_phase "$phase_results" "$blocker" mac-ideas \
    run_phase "$apps_dir/uitests/fixtures/ideas.json" mac_ideas
  run_recorded_phase "$phase_results" "$blocker" mac-bubbles \
    run_phase "$apps_dir/uitests/fixtures/long-reply.json" mac_bubbles
  run_recorded_phase "$phase_results" "$blocker" mac-long-chat \
    run_phase "$apps_dir/uitests/fixtures/long-chat.json" mac_long_chat
  run_recorded_phase "$phase_results" "$blocker" mac-attachments \
    run_phase "$chat" mac_attachments
  run_recorded_phase "$phase_results" "$blocker" mac-pictures \
    run_phase "$chat" mac_pictures
  run_recorded_phase "$phase_results" "$blocker" mac-scheduled-chip \
    run_phase "$chat" mac_scheduled_chip
  run_recorded_phase "$phase_results" "$blocker" mac-permissions run_phase "$chat" mac_permissions
  run_recorded_phase "$phase_results" "$blocker" mac-pairing run_pairing mac_pairing
  run_recorded_phase "$phase_results" "$blocker" mac-offline run_phase "$chat" mac_offline
  run_recorded_phase "$phase_results" "$blocker" mac-offline-live run_phase "$chat" mac_offline_live
  run_recorded_phase "$phase_results" "$blocker" mac-recover run_phase "$chat" mac_recover
  run_recorded_phase "$phase_results" "$blocker" mac-stopped mac_stopped
}

# The iOS phases, in order. They need the iOS build and the booted
# simulator. The boot is waited for here, not in a phase's subshell: only
# the shell that started it can wait for it.
IOS_PHASE_COUNT=14
run_ios_phases() {
  chat="$apps_dir/uitests/fixtures/chat-reply.json"
  run_recorded_phase "$phase_results" "" ios-build build_ios
  if wait "$boot_pid"; then
    record_phase "$phase_results" ios-simulator-boot passed ""
  else
    cat "$boot_log" >&2
    record_phase "$phase_results" ios-simulator-boot failed "see the boot log above"
  fi
  boot_pid=""
  blocker=$(failed_step "$phase_results" ios-build)
  [ -n "$blocker" ] || blocker=$(failed_step "$phase_results" ios-simulator-boot)
  if [ "${MAX_UI_CADENCE_ONLY:-0}" = "1" ]; then
    IOS_PHASE_COUNT=3
    rm -f "$(artifacts_root_dir)/cadence-results/chat-cadence-ios.json"
    run_recorded_phase "$phase_results" "$blocker" ios-cadence \
      run_phase "$apps_dir/uitests/fixtures/chat-cadence.json" run_cadence MaxIOS "$ios_destination" ios
    return
  fi
  run_recorded_phase "$phase_results" "$blocker" ios-chat run_phase "$chat" ios_chat
  run_recorded_phase "$phase_results" "$blocker" ios-approvals-act run_approvals 120 ios_approvals_act
  run_recorded_phase "$phase_results" "$blocker" ios-approvals-expire run_approvals 30 ios_approvals_expire
  run_recorded_phase "$phase_results" "$blocker" ios-full-text-approvals run_full_text_approvals ios_full_text_approvals
  run_recorded_phase "$phase_results" "$blocker" ios-ideas \
    run_phase "$apps_dir/uitests/fixtures/ideas.json" ios_ideas
  run_recorded_phase "$phase_results" "$blocker" ios-bubbles \
    run_phase "$apps_dir/uitests/fixtures/long-reply.json" ios_bubbles
  run_recorded_phase "$phase_results" "$blocker" ios-long-chat \
    run_phase "$apps_dir/uitests/fixtures/long-chat.json" ios_long_chat
  run_recorded_phase "$phase_results" "$blocker" ios-attachments \
    run_phase "$chat" ios_attachments
  run_recorded_phase "$phase_results" "$blocker" ios-pictures \
    run_phase "$chat" ios_pictures
  run_recorded_phase "$phase_results" "$blocker" ios-scheduled-chip \
    run_phase "$chat" ios_scheduled_chip
  run_recorded_phase "$phase_results" "$blocker" ios-permissions run_phase "$chat" ios_permissions
  run_recorded_phase "$phase_results" "$blocker" ios-recover run_phase "$chat" ios_recover
}
