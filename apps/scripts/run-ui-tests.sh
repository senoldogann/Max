#!/bin/sh
# Run the Mac and iOS XCUITest suites against a throwaway maxd with the
# scripted provider. Usage, from anywhere: apps/scripts/run-ui-tests.sh
#
# Needs Xcode, XcodeGen's generated Max.xcodeproj, uv, and nothing listening
# on 127.0.0.1:8770/8771. The Mac suite needs Automation Mode; on a personal
# Mac the first run asks for the owner's password.
#
# The suites run in phases (run_phase): each phase gets its own fresh maxd
# and data directory, because the scripted provider's turns are consumed in
# order and some flows mutate engine state, so a phase that needs its own
# fixture or a clean engine must not share the chat phase's maxd. A phase
# is a fixture plus a command (a shell function below, or a single command
# such as `env TEST_RUNNER_...=1 xcodebuild ...`); start_maxd exports
# TEST_RUNNER_MAX_DATA_DIR for the command, which xcodebuild strips to
# MAX_DATA_DIR before handing it to the test runner.
#
# Phases: the chat fixture with both full suites (guarded tests for other
# fixtures skip), then the ideas fixture with only the Mac ideas tests
# (MAX_E2E_IDEAS=1), then the ideas fixture again, fresh, with only the
# iOS ideas tests.
set -eu

apps_dir=$(cd "$(dirname "$0")/.." && pwd)
data_dir=""
ready_file=""
maxd_script=""

stop_maxd() {
  if [ -n "$maxd_script" ]; then
    kill "$maxd_script" 2>/dev/null || true
    wait "$maxd_script" 2>/dev/null || true
    maxd_script=""
  fi
  if [ -n "$data_dir" ]; then
    rm -rf "$data_dir" "$ready_file"
    data_dir=""
    ready_file=""
    TEST_RUNNER_MAX_DATA_DIR=""
    export TEST_RUNNER_MAX_DATA_DIR
  fi
  # e2e-maxd.sh refuses to start while 8770/8771 are taken, so wait for
  # the stopped maxd to release them before the next phase starts one.
  attempt=0
  while [ "$attempt" -lt 40 ]; do
    if ! python3 -c '
import socket, sys
for port in (8770, 8771):
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            sys.exit(0)
sys.exit(1)
'; then
      return
    fi
    attempt=$((attempt + 1))
    sleep 0.25
  done
  echo "e2e maxd ports 8770/8771 still in use after stopping maxd" >&2
  exit 1
}
trap stop_maxd EXIT INT TERM

start_maxd() {
  data_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-ui.XXXXXX")
  ready_file="$data_dir.ready"
  TEST_RUNNER_MAX_DATA_DIR="$data_dir"
  export TEST_RUNNER_MAX_DATA_DIR
  "$apps_dir/scripts/e2e-maxd.sh" "$1" "$data_dir" >"$ready_file" &
  maxd_script=$!

  # e2e-maxd.sh prints the data dir only after its own maxd answers an
  # authenticated request.
  attempt=0
  until [ -s "$ready_file" ]; do
    if ! kill -0 "$maxd_script" 2>/dev/null; then
      echo "e2e maxd exited before it was ready" >&2
      exit 1
    fi
    attempt=$((attempt + 1))
    if [ "$attempt" -gt 120 ]; then
      echo "e2e maxd was not ready after 60 s" >&2
      exit 1
    fi
    sleep 0.5
  done
}

# run_phase <fixture> <command...>: start a fresh maxd on the fixture,
# run the command against it, then stop maxd. A failing command stops
# the script with its status (set -e) and the trap stops maxd.
run_phase() {
  fixture=$1
  shift
  start_maxd "$fixture"
  "$@"
  stop_maxd
}

# The newest available iPhone simulator, so the script does not depend on
# one device name being installed.
iphone=$(xcrun simctl list devices available -j | /usr/bin/python3 -c '
import json, sys
runtimes = json.load(sys.stdin)["devices"]
for runtime in sorted(runtimes, reverse=True):
    if ".iOS-" in runtime:
        for device in runtimes[runtime]:
            if device["name"].startswith("iPhone"):
                print(device["udid"])
                raise SystemExit(0)
raise SystemExit("no available iPhone simulator")
')

cd "$apps_dir"

# The chat phase: the full Mac suite, then the full iOS suite, against
# one chat-fixture maxd. Guarded tests for other fixtures skip here.
chat_suites() {
  xcodebuild test \
    -project Max.xcodeproj -scheme MaxMac -destination 'platform=macOS'
  xcodebuild test \
    -project Max.xcodeproj -scheme MaxIOS -destination "platform=iOS Simulator,id=$iphone"
}
run_phase "$apps_dir/uitests/fixtures/chat-reply.json" chat_suites

# The approvals phases (task 102): the approval class per platform on
# the approvals fixture, where every turn asks. The 12 s approval
# timeout (test mode only) leaves allow/deny time to act -- they assert
# within 8 s -- and lets the expire flow finish.
approvals_mac() {
  TEST_RUNNER_MAX_E2E_APPROVALS=1 xcodebuild test \
    -project Max.xcodeproj -scheme MaxMac -destination 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests
}
approvals_ios() {
  TEST_RUNNER_MAX_E2E_APPROVALS=1 xcodebuild test \
    -project Max.xcodeproj -scheme MaxIOS \
    -destination "platform=iOS Simulator,id=$iphone" \
    -only-testing:MaxIOSUITests/MaxIOSApprovalUITests
}
MAX_APPROVAL_TIMEOUT_SECONDS=12
export MAX_APPROVAL_TIMEOUT_SECONDS
run_phase "$apps_dir/uitests/fixtures/approvals.json" approvals_mac
run_phase "$apps_dir/uitests/fixtures/approvals.json" approvals_ios
unset MAX_APPROVAL_TIMEOUT_SECONDS

# The ideas phases (task 104): one fresh ideas-fixture maxd per platform,
# because the fixture's scripted turns are consumed in order and
# accept/dismiss mutate the open ideas.
run_phase "$apps_dir/uitests/fixtures/ideas.json" \
  env TEST_RUNNER_MAX_E2E_IDEAS=1 xcodebuild test \
  -project Max.xcodeproj -scheme MaxMac -destination 'platform=macOS' \
  -only-testing:MaxMacUITests/MaxMacIdeasUITests
run_phase "$apps_dir/uitests/fixtures/ideas.json" \
  env TEST_RUNNER_MAX_E2E_IDEAS=1 xcodebuild test \
  -project Max.xcodeproj -scheme MaxIOS -destination "platform=iOS Simulator,id=$iphone" \
  -only-testing:MaxIOSUITests/MaxIOSIdeasUITests

# The pairing phase (task 103): a fresh chat-fixture maxd with short
# pairing windows (test mode only), so the expired-code and unanswered
# flows finish in seconds; codes are one-time and the flows change device
# state, so it cannot share the chat phase's maxd. start_maxd hands the
# exported windows to maxd; the test reads the same values, and the
# exports are undone before the offline phase.
export MAX_PAIRING_CODE_SECONDS=10 MAX_PAIRING_CONFIRM_SECONDS=30
run_phase "$apps_dir/uitests/fixtures/chat-reply.json" \
  env TEST_RUNNER_MAX_E2E_PAIRING=1 \
  TEST_RUNNER_MAX_PAIRING_CODE_SECONDS="$MAX_PAIRING_CODE_SECONDS" \
  TEST_RUNNER_MAX_PAIRING_CONFIRM_SECONDS="$MAX_PAIRING_CONFIRM_SECONDS" \
  xcodebuild test \
  -project Max.xcodeproj -scheme MaxMac -destination 'platform=macOS' \
  -only-testing:MaxMacUITests/MaxMacPairingUITests
unset MAX_PAIRING_CODE_SECONDS MAX_PAIRING_CONFIRM_SECONDS

# The offline phase (task 102, Mac only): prime the cached
# history against the live maxd, kill maxd here -- the Mac test runner
# may not be allowed to signal another process -- then relaunch onto
# the read-only cache. The pid file names the e2e-maxd.sh this phase
# started; its trap stops maxd and keeps the data directory, and
# run_phase's stop_maxd then only removes the directory.
offline_mac() {
  TEST_RUNNER_MAX_E2E_OFFLINE_PRIME=1 xcodebuild test \
    -project Max.xcodeproj -scheme MaxMac -destination 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testOfflineHistoryPrime
  kill "$(cat "$data_dir/e2e-maxd.pid")"
  wait "$maxd_script" 2>/dev/null || true
  maxd_script=""
  TEST_RUNNER_MAX_E2E_OFFLINE=1 xcodebuild test \
    -project Max.xcodeproj -scheme MaxMac -destination 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacApprovalUITests/testOfflineHistoryIsReadOnly
}
run_phase "$apps_dir/uitests/fixtures/chat-reply.json" offline_mac

# run_signalled_test <signal-file> <only-testing> <on-signal command...>:
# run one Mac XCUITest in the background, wait for the signal file it
# writes into the data directory, run the on-signal command (kill or
# start maxd), then wait for the test. The caller exports the phase's
# TEST_RUNNER_MAX_E2E_* flag before calling, so the test runs in its
# own phase. A test that exits before signalling, or never signals
# within 240 s, fails here rather than passing without the scripted
# step. Shared with the stopped phase (task 112, #134) once it merges:
# its on-signal command starts maxd on the same data directory
# instead of killing it.
run_signalled_test() {
  signal_file=$1
  only_testing=$2
  shift 2
  xcodebuild test \
    -project Max.xcodeproj -scheme MaxMac -destination 'platform=macOS' \
    -only-testing:"$only_testing" &
  signalled_test=$!
  attempt=0
  while [ ! -e "$signal_file" ]; do
    if ! kill -0 "$signalled_test" 2>/dev/null; then
      wait "$signalled_test" || true
      echo "signalled test exited before writing $signal_file" >&2
      exit 1
    fi
    attempt=$((attempt + 1))
    if [ "$attempt" -gt 480 ]; then
      kill "$signalled_test" 2>/dev/null || true
      echo "signalled test did not write $signal_file after 240 s" >&2
      exit 1
    fi
    sleep 0.5
  done
  "$@"
  wait "$signalled_test"
  signalled_test=""
}

# Kill the e2e maxd this phase started, through the pid file
# e2e-maxd.sh wrote in the data directory; its trap stops maxd and
# keeps the data directory, and run_phase's stop_maxd then only
# removes the directory.
kill_live_maxd() {
  kill "$(cat "$data_dir/e2e-maxd.pid")"
  wait "$maxd_script" 2>/dev/null || true
  maxd_script=""
}

# The live-offline phase (task 111, Mac only, last): one test, one
# xcodebuild invocation. The test sends one turn against the live
# maxd, writes offline-live-ready into the data directory, and this
# script kills maxd through the pid file -- the Mac test runner may
# not be allowed to signal another process -- while the same test,
# in the same app instance, watches the not-reachable line appear
# within 10 s of the signal. Two invocations cannot work: CI on #133
# showed the XCUITest session ends the app when the first invocation
# ends, so an attach test in a second invocation never finds the
# primed app.
offline_live_mac() {
  export TEST_RUNNER_MAX_E2E_OFFLINE_LIVE=1
  run_signalled_test "$data_dir/offline-live-ready" \
    "MaxMacUITests/MaxMacApprovalUITests/testOfflineLiveNoticesKilledMaxd" \
    kill_live_maxd
  unset TEST_RUNNER_MAX_E2E_OFFLINE_LIVE
}
run_phase "$apps_dir/uitests/fixtures/chat-reply.json" offline_live_mac
