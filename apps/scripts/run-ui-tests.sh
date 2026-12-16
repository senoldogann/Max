#!/bin/sh
# Run the Mac and iOS XCUITest suites against a throwaway maxd with the
# scripted provider. Usage, from anywhere:
#
#   apps/scripts/run-ui-tests.sh          # both platforms
#   apps/scripts/run-ui-tests.sh mac      # the Mac suite only
#   apps/scripts/run-ui-tests.sh ios      # the iOS suite only
#
# CI runs one platform per job on its own runner, so the wall time is the
# slower half; no argument runs both, Mac first. Needs Xcode, XcodeGen's
# Max.xcodeproj, uv, nothing on 127.0.0.1:8770/8771 and 8772 free for the
# signal listener. Mac UI tests need Automation Mode, a password prompt.
#
# MAX_PORT and MAX_TAILNET_PORT move the test maxd and the apps under test
# off 8770/8771, so the iOS suite can run beside the owner's maxd.
# MAX_UI_TEST_SIMULATOR picks the iPhone simulator by udid instead of the
# newest one. The Mac app under test still uses the owner's Application
# Support/Max, Caches/Max and login item: run the Mac suite only on a Mac
# without an installed Max.
#
# The engine environment is built once, before the phases and before the
# simulator boot, as its own logged step, and each phase starts maxd with
# --no-sync. Inside the first phase's readiness wait that build took 27.5 s
# on a CI runner and the wait gave up on a maxd that was still starting
# (task 475). Both start waits are deadline checks of MAX_E2E_START_SECONDS
# (default 90) against the clock.
#
# Each scheme is built once (build-for-testing) into the derived data the
# workflow uses, the simulator boots next to the iOS build, and every phase
# runs test-without-building: a fresh maxd and data directory per phase.
# Every phase runs even after an earlier one failed; a phase whose build or
# simulator failed is reported as not run. The script ends with a summary of
# all phases and fails unless every planned phase passed.
#
# A failed phase keeps what explains it (its app log, the test result bundle
# of each xcodebuild run and the maxd log of its data directory) in
# UI_TEST_ARTIFACTS_DIR/<phase>; a passing phase keeps nothing, the run prints
# each kept folder with its size, and the summary names it. The test maxd's
# device token is redacted from everything kept before it can be uploaded.
# The phase a cancelled job stopped in is the exception: its files are kept as
# the run left them, without the token search or the size bound.
#
# Mac: chat, approvals 120/30, waiting approval, ideas, bubbles, attachments,
# permissions, pairing, offline, live, recover, stopped. iOS: chat, approvals
# 120/30, ideas, bubbles, attachments, permissions, recover.
set -eu

apps_dir=$(cd "$(dirname "$0")/.." && pwd)
MAX_PORT=${MAX_PORT:-8770}
MAX_TAILNET_PORT=${MAX_TAILNET_PORT:-8771}
MAX_E2E_START_SECONDS=${MAX_E2E_START_SECONDS:-90}
# The numeric settings are checked first, before anything is created or started.
. "$apps_dir/scripts/ui-test-settings.sh"
validate_ui_test_settings
export MAX_E2E_START_SECONDS
TEST_RUNNER_MAX_PORT=$MAX_PORT
export MAX_PORT MAX_TAILNET_PORT TEST_RUNNER_MAX_PORT
data_dir=""
ready_file=""
maxd_script=""
signal_listener=""
phase_fixture=""
boot_log=$(mktemp "${TMPDIR:-/tmp}/max-ui-boot.XXXXXX")
boot_pid=""
phase_results=$(mktemp "${TMPDIR:-/tmp}/max-ui-phases.XXXXXX")
signalled_test=""

port_in_use() {
  python3 -c '
import socket, sys
with socket.socket() as probe:
    sys.exit(0 if probe.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
' "$1"
}

# start_signal_listener <name>...: serve one POST /signal/<name> per name on
# 127.0.0.1:8772, writing <data-dir>/<name> for each, and exit once every
# name arrived. The sandboxed Mac runner cannot write into the data
# directory, so the test signals over HTTP. A name the
# listener was not started for answers 404, so a test signalling the wrong
# name fails instead of moving the script on. Refuses to start while 8772
# is taken.
start_signal_listener() {
  if port_in_use 8772; then
    echo "refusing to start signal listener: something already listens on 127.0.0.1:8772" >&2
    exit 1
  fi
  python3 -c '
import http.server, sys, threading
data_dir, names = sys.argv[1], set(sys.argv[2:])
class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path.startswith("/signal/"):
            name = self.path[len("/signal/"):]
        else:
            name = ""
        if name in names:
            with open(data_dir + "/" + name, "w") as f:
                f.write("")
            names.discard(name)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")
            if not names:
                threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self.send_response(404)
            self.end_headers()
    def log_message(self, *args):
        pass
http.server.HTTPServer(("127.0.0.1", 8772), Handler).serve_forever()
' "$data_dir" "$@" &
  signal_listener=$!
  attempt=0
  until port_in_use 8772; do
    if ! kill -0 "$signal_listener" 2>/dev/null; then
      echo "signal listener exited before listening on 127.0.0.1:8772" >&2
      exit 1
    fi
    attempt=$((attempt + 1))
    if [ "$attempt" -gt 20 ]; then
      stop_signal_listener
      echo "signal listener did not listen on 127.0.0.1:8772 after 5 s" >&2
      exit 1
    fi
    sleep 0.25
  done
}

stop_signal_listener() {
  if [ -n "$signal_listener" ]; then
    kill "$signal_listener" 2>/dev/null || true
    wait "$signal_listener" 2>/dev/null || true
    signal_listener=""
  fi
}

stop_maxd() {
  stop_signal_listener
  if [ -n "$maxd_script" ]; then
    kill "$maxd_script" 2>/dev/null || true
    wait "$maxd_script" 2>/dev/null || true
    maxd_script=""
  fi
  if [ -n "$data_dir" ]; then
    # Print what maxd said before the only copy goes with the data directory:
    # the job log is where this was read from before.
    if [ -s "$data_dir/maxd.log" ]; then
      echo "=== maxd log of this phase" >&2
      cat "$data_dir/maxd.log" >&2
    fi
    rm -rf "$data_dir" "$ready_file"
    data_dir=""
    ready_file=""
    phase_fixture=""
    TEST_RUNNER_MAX_DATA_DIR=""
    export TEST_RUNNER_MAX_DATA_DIR
  fi
  # e2e-maxd.sh refuses to start while its ports are taken; wait for the
  # stopped maxd to release them.
  attempt=0
  while [ "$attempt" -lt 40 ]; do
    if ! port_in_use "$MAX_PORT" && ! port_in_use "$MAX_TAILNET_PORT"; then
      return
    fi
    attempt=$((attempt + 1))
    sleep 0.25
  done
  echo "e2e maxd ports $MAX_PORT/$MAX_TAILNET_PORT still in use after stopping maxd" >&2
  exit 1
}

clean_up() {
  # An interrupt can end the run while a test runs; the test process goes first.
  if command -v stop_every_test_process >/dev/null 2>&1; then stop_every_test_process; fi
  stop_maxd
  if [ -n "$boot_pid" ]; then
    kill "$boot_pid" 2>/dev/null || true
    wait "$boot_pid" 2>/dev/null || true
    boot_pid=""
  fi
  rm -f "$boot_log" "$phase_results"
}
trap clean_up EXIT INT TERM

# phase_cleanup: the EXIT trap of every recorded phase's subshell. A phase
# that failed keeps what explains it, collected before its maxd log goes with
# the data directory; a passing phase keeps nothing, so its collection, which
# costs a log query and a copy, is skipped. It then stops
# a test still running in the background and the phase's maxd, so a failed
# phase leaves nothing behind for the next one.
phase_cleanup() {
  cleanup_status=$?
  if [ "$cleanup_status" -ne 0 ]; then
    collect_phase_artifacts
  fi
  if [ -n "$signalled_test" ]; then
    stop_test_process
    kill "$signalled_test" 2>/dev/null || true
    wait "$signalled_test" 2>/dev/null || true
    signalled_test=""
  fi
  if [ -n "$maxd_script$data_dir$signal_listener" ]; then
    stop_maxd
  fi
  # The phase's own status, so a cleanup command cannot turn a failed phase
  # into a pass.
  exit "$cleanup_status"
}

start_maxd() {
  data_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-ui.XXXXXX")
  ready_file="$data_dir.ready"
  TEST_RUNNER_MAX_DATA_DIR="$data_dir"
  export TEST_RUNNER_MAX_DATA_DIR
  start_maxd_on "$1"
}

# start_maxd_on <fixture>: start maxd on the data_dir already set (the
# stopped phase creates its directory before maxd exists). The outer wait gets
# 10 s more than the start script's own, so the inner wait, which is closer to
# maxd, is the one that says why it gave up.
start_maxd_on() {
  "$apps_dir/scripts/e2e-maxd.sh" "$1" "$data_dir" >"$ready_file" &
  maxd_script=$!
  wait_for_start_script "$maxd_script" "$((MAX_E2E_START_SECONDS + 10))" \
    "$data_dir/maxd.log" phase_maxd_ready || exit 1
}

# phase_maxd_ready: e2e-maxd.sh prints the data directory on stdout only once
# its own maxd answered an authenticated request.
phase_maxd_ready() {
  [ -s "$ready_file" ]
}

# run_phase <fixture> <command...>: start a fresh maxd on the fixture, run
# the command against it, then stop maxd.
run_phase() {
  fixture=$1
  shift
  phase_fixture=$fixture
  start_maxd "$fixture"
  "$@"
  stop_maxd
}

# The platform to run: mac, ios, or (with no argument) both, Mac first.
platform=${1:-all}
case "$platform" in
  mac) run_mac=1 run_ios=0 ;;
  ios) run_mac=0 run_ios=1 ;;
  all|both) run_mac=1 run_ios=1 ;;
  *)
    echo "usage: $0 [mac|ios]" >&2
    exit 2
    ;;
esac

ios_destination=""
if [ "$run_ios" -eq 1 ] && [ "${MAX_E2E_REPLY_TIMING:-0}" = 1 ] &&
   [ -z "${MAX_UI_TEST_SIMULATOR:-}" ]; then
  echo "reply timing needs MAX_UI_TEST_SIMULATOR to pin the iPhone destination" >&2
  exit 2
fi
if [ "$run_ios" -eq 1 ]; then
  # The newest available iPhone simulator, so the script does not depend on
  # one device name being installed, unless MAX_UI_TEST_SIMULATOR names one.
  iphone=${MAX_UI_TEST_SIMULATOR:-}
  [ -n "$iphone" ] || iphone=$(xcrun simctl list devices available -j | /usr/bin/python3 -c '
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
  ios_destination="platform=iOS Simulator,id=$iphone"
fi

cd "$apps_dir"

# build_engine: build the engine environment once, before any phase, and log
# how long it took. The phases then start maxd with E2E_MAXD_NO_SYNC=1, so no
# phase builds the environment inside its start wait.
build_engine() {
  engine_dir=$(cd "$apps_dir/../engine" && pwd)
  echo "=== Building the engine environment" >&2
  build_started=$(date +%s)
  if ! (cd "$engine_dir" && uv sync --frozen --compile-bytecode); then
    echo "=== Building the engine environment failed, so no phase can start maxd" >&2
    exit 1
  fi
  echo "=== Engine environment ready in $(($(date +%s) - build_started)) s" >&2
  E2E_MAXD_NO_SYNC=1
  export E2E_MAXD_NO_SYNC
}

build_engine

# Boot the iPhone simulator in the background after the engine build: a cold
# boot on a CI runner spends minutes in data migration, and neither the build
# nor the Mac phases need it, so it overlaps the Xcode builds below. It stays
# after the engine build on purpose (task 494): the iOS job's identical
# `uv sync --frozen --compile-bytecode` took 89-200 s beside a booting
# simulator and 3 s on the Mac job, which boots nothing, so the only thing
# the two jobs differ in at that moment is the cold boot; it is kept off a
# CPU-bound build and CI shows whether that was the whole cost. The boot
# still has the Xcode builds to overlap, and the phases start later than both.
if [ "$run_ios" -eq 1 ]; then
  xcrun simctl bootstatus "$iphone" -b >"$boot_log" 2>&1 &
  boot_pid=$!
fi

# Build each platform's scheme once, into the derived data the workflow's
# build steps use, so the phases below only run tests on that build, and
# no phase compiles or links anything.
# The Mac app is signed ad hoc: without the keychain access group, which
# needs a provisioning profile (see project.yml). With it, macOS refuses to
# launch the app at all. The team is emptied because xcodebuild also reads
# build settings from the environment: a MAX_DEVELOPMENT_TEAM exported in
# the shell would sign this build for the team.
build_mac() {
  xcodebuild build-for-testing \
    -project Max.xcodeproj -scheme MaxMac \
    -destination 'platform=macOS' \
    MAX_DEVELOPMENT_TEAM= \
    MAX_MAC_ENTITLEMENTS=
}

# The iOS build needs no booted device; the wait for the boot is before the
# first iOS test, so the cold boot overlaps the build.
build_ios() {
  xcodebuild build-for-testing \
    -project Max.xcodeproj -scheme MaxIOS \
    -destination "$ios_destination"
}

# ui_test <scheme> <destination> [xcodebuild arguments...]: one test run
# against the one build, so no invocation compiles or links anything. Each
# attempt writes its own log and result bundle under the phase, and a refused
# Simulator launch runs the same invocation again.
ui_test() {
  ui_scheme=$1
  ui_destination=$2
  shift 2
  run_test_attempts "$ui_scheme" "$ui_destination" "$@"
}

# run_approvals <window> <phase-command...>: an approvals phase whose maxd
# and test runner share that approval window, in seconds. The window and
# the phase flag are unset after the phase so no later phase inherits them.
run_approvals() {
  approval_window=$1
  shift
  MAX_APPROVAL_TIMEOUT_SECONDS=$approval_window
  TEST_RUNNER_MAX_APPROVAL_TIMEOUT_SECONDS=$approval_window
  TEST_RUNNER_MAX_E2E_APPROVALS=1
  export MAX_APPROVAL_TIMEOUT_SECONDS TEST_RUNNER_MAX_APPROVAL_TIMEOUT_SECONDS
  export TEST_RUNNER_MAX_E2E_APPROVALS
  run_phase "$apps_dir/uitests/fixtures/approvals.json" "$@"
  unset MAX_APPROVAL_TIMEOUT_SECONDS TEST_RUNNER_MAX_APPROVAL_TIMEOUT_SECONDS
  unset TEST_RUNNER_MAX_E2E_APPROVALS
}

# The full-text approvals fixture (task 361): every turn asks as a SOUL.md
# write with a long full-text row, on the approvals window and flags plus
# its own, so only the full-text tests run against it.
run_full_text_approvals() {
  TEST_RUNNER_MAX_E2E_FULL_TEXT=1
  export TEST_RUNNER_MAX_E2E_FULL_TEXT
  MAX_APPROVAL_TIMEOUT_SECONDS=120
  TEST_RUNNER_MAX_APPROVAL_TIMEOUT_SECONDS=120
  TEST_RUNNER_MAX_E2E_APPROVALS=1
  export MAX_APPROVAL_TIMEOUT_SECONDS TEST_RUNNER_MAX_APPROVAL_TIMEOUT_SECONDS
  export TEST_RUNNER_MAX_E2E_APPROVALS
  run_phase "$apps_dir/uitests/fixtures/approvals-full-text.json" "$@"
  unset MAX_APPROVAL_TIMEOUT_SECONDS TEST_RUNNER_MAX_APPROVAL_TIMEOUT_SECONDS
  unset TEST_RUNNER_MAX_E2E_APPROVALS TEST_RUNNER_MAX_E2E_FULL_TEXT
}

# run_pairing <phase-command...>: maxd and the runner share the short
# pairing windows (test mode only), so maxd must get them before it starts,
# or the expired-code test sees the 300 s default.
run_pairing() {
  MAX_PAIRING_CODE_SECONDS=10
  MAX_PAIRING_CONFIRM_SECONDS=30
  TEST_RUNNER_MAX_E2E_PAIRING=1
  TEST_RUNNER_MAX_PAIRING_CODE_SECONDS=$MAX_PAIRING_CODE_SECONDS
  TEST_RUNNER_MAX_PAIRING_CONFIRM_SECONDS=$MAX_PAIRING_CONFIRM_SECONDS
  export MAX_PAIRING_CODE_SECONDS MAX_PAIRING_CONFIRM_SECONDS
  export TEST_RUNNER_MAX_E2E_PAIRING TEST_RUNNER_MAX_PAIRING_CODE_SECONDS
  export TEST_RUNNER_MAX_PAIRING_CONFIRM_SECONDS
  run_phase "$apps_dir/uitests/fixtures/chat-reply.json" "$@"
  unset MAX_PAIRING_CODE_SECONDS MAX_PAIRING_CONFIRM_SECONDS
  unset TEST_RUNNER_MAX_E2E_PAIRING TEST_RUNNER_MAX_PAIRING_CODE_SECONDS
  unset TEST_RUNNER_MAX_PAIRING_CONFIRM_SECONDS
}

# The phase functions, recorder, failed-phase artifacts, start wait and
# waiting-approval seed live in their own files, sourced here.
. "$apps_dir/scripts/ui-test-maxd-wait.sh"
. "$apps_dir/scripts/ui-test-phases-record.sh"
. "$apps_dir/scripts/ui-test-failed-artifacts.sh"
. "$apps_dir/scripts/ui-test-launch-retry.sh"
. "$apps_dir/scripts/ui-test-seed-waiting.sh"
. "$apps_dir/scripts/run-ui-tests-phases.sh"
. "$apps_dir/scripts/run-ui-tests-long-chat.sh"

planned_phases=0
if [ "${MAX_E2E_REPLY_TIMING:-0}" = 1 ]; then
  . "$apps_dir/scripts/run-ui-tests-reply-timing.sh"
  if [ "$run_mac" -eq 1 ]; then
    run_reply_timing_phases mac
  fi
  if [ "$run_ios" -eq 1 ]; then
    run_reply_timing_phases ios
  fi
  summarise_phases "$phase_results" "$planned_phases"
  exit $?
fi
if [ "$run_mac" -eq 1 ]; then
  run_mac_phases
  planned_phases=$((planned_phases + MAC_PHASE_COUNT))
fi
if [ "$run_ios" -eq 1 ]; then
  run_ios_phases
  planned_phases=$((planned_phases + IOS_PHASE_COUNT))
fi
summarise_phases "$phase_results" "$planned_phases"
