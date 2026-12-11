#!/bin/sh
# Run the Mac and iOS XCUITest suites against a throwaway maxd with the
# scripted provider. Usage, from anywhere:
#
#   apps/scripts/run-ui-tests.sh          # both platforms
#   apps/scripts/run-ui-tests.sh mac      # the Mac suite only
#   apps/scripts/run-ui-tests.sh ios      # the iOS suite only
#
# CI (task 115) runs one platform per job on its own runner, so the wall
# time is the slower half; no argument runs both, Mac first, so a local run
# is still one command. Needs Xcode, XcodeGen's Max.xcodeproj, uv, and
# nothing on 127.0.0.1:8770/8771, or on 8772 for the signal listener. Mac UI
# tests need Automation Mode (a password prompt on a personal Mac).
#
# MAX_PORT and MAX_TAILNET_PORT move the test maxd and the apps under test
# off 8770/8771, so the iOS suite can run beside the owner's maxd.
# MAX_UI_TEST_SIMULATOR picks the iPhone simulator by udid instead of the
# newest one. The Mac app under test still uses the owner's Application
# Support/Max, Caches/Max and login item, so run the Mac suite only on a
# Mac without an installed Max.
#
# Each scheme is built once (build-for-testing) into the derived data the
# workflow uses, the simulator boots next to the iOS build, and every phase
# runs test-without-building: a fresh maxd and data directory per phase.
#
# Mac: chat, approvals 120/12, ideas, permissions, pairing, offline, live,
# recover, stopped. iOS: chat, approvals 120/12, ideas, permissions, recover.
set -eu

apps_dir=$(cd "$(dirname "$0")/.." && pwd)
MAX_PORT=${MAX_PORT:-8770}
MAX_TAILNET_PORT=${MAX_TAILNET_PORT:-8771}
TEST_RUNNER_MAX_PORT=$MAX_PORT
export MAX_PORT MAX_TAILNET_PORT TEST_RUNNER_MAX_PORT
data_dir=""
ready_file=""
maxd_script=""
signal_listener=""
phase_fixture=""
boot_log=$(mktemp "${TMPDIR:-/tmp}/max-ui-boot.XXXXXX")
boot_pid=""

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
# directory (CI on #133), so the test signals over HTTP. A name the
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
  stop_maxd
  if [ -n "$boot_pid" ]; then
    kill "$boot_pid" 2>/dev/null || true
    wait "$boot_pid" 2>/dev/null || true
    boot_pid=""
  fi
  rm -f "$boot_log"
}
trap clean_up EXIT INT TERM

start_maxd() {
  data_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-ui.XXXXXX")
  ready_file="$data_dir.ready"
  TEST_RUNNER_MAX_DATA_DIR="$data_dir"
  export TEST_RUNNER_MAX_DATA_DIR
  start_maxd_on "$1"
}

# start_maxd_on <fixture>: start maxd on the data_dir already set (the
# stopped phase creates its directory before maxd exists).
start_maxd_on() {
  "$apps_dir/scripts/e2e-maxd.sh" "$1" "$data_dir" >"$ready_file" &
  maxd_script=$!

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

# Boot the iPhone simulator in the background: a cold boot on a CI runner
# spends minutes in data migration, and neither the build nor the Mac
# phases need it. The iOS build waits for it below.
if [ "$run_ios" -eq 1 ]; then
  xcrun simctl bootstatus "$iphone" -b >"$boot_log" 2>&1 &
  boot_pid=$!
fi

# Build each platform's scheme once, into the derived data the workflow's
# build steps use, so the phases below only run tests on that build, and
# no phase compiles or links anything (task 115).
if [ "$run_mac" -eq 1 ]; then
  # No team here, so the app is signed ad hoc: without the keychain access
  # group, which needs a provisioning profile (see project.yml). With it,
  # macOS refuses to launch the app at all.
  xcodebuild build-for-testing \
    -project Max.xcodeproj -scheme MaxMac \
    -destination 'platform=macOS' \
    MAX_MAC_ENTITLEMENTS=
fi
if [ "$run_ios" -eq 1 ]; then
  # The build needs no booted device; the wait for the boot is before the
  # first iOS test, so the cold boot overlaps the build.
  xcodebuild build-for-testing \
    -project Max.xcodeproj -scheme MaxIOS \
    -destination "$ios_destination"
fi

# ui_test <scheme> <destination> [xcodebuild arguments...]: one test run
# against the one build, so no invocation compiles or links anything.
ui_test() {
  ui_scheme=$1
  ui_destination=$2
  shift 2
  xcodebuild test-without-building \
    -project Max.xcodeproj -scheme "$ui_scheme" \
    -destination "$ui_destination" "$@"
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

# await_signal <name>: wait for the signal file the listener writes for
# <name>. A test that exits before signalling, or never signals within
# 240 s, fails the phase here instead of passing without the scripted step.
await_signal() {
  signal_file="$data_dir/$1"
  attempt=0
  while [ ! -e "$signal_file" ]; do
    if ! kill -0 "$signalled_test" 2>/dev/null; then
      wait "$signalled_test" || true
      stop_signal_listener
      echo "signalled test exited before signalling $1" >&2
      exit 1
    fi
    attempt=$((attempt + 1))
    if [ "$attempt" -gt 480 ]; then
      kill "$signalled_test" 2>/dev/null || true
      stop_signal_listener
      echo "signalled test did not signal $1 after 240 s" >&2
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
# test is waited for. The recover phases (task 116) kill maxd on the first
# signal and restart it on the second, in one xcodebuild invocation: a
# second invocation cannot rejoin the app (CI on #133).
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

# The phase functions live in their own file, sourced here so the
# helpers above and the dispatch below stay in one place.
. "$apps_dir/scripts/run-ui-tests-phases.sh"

if [ "$run_mac" -eq 1 ]; then
  run_phase "$apps_dir/uitests/fixtures/chat-reply.json" mac_chat
  run_approvals 120 mac_approvals_act
  run_approvals 12 mac_approvals_expire
  run_phase "$apps_dir/uitests/fixtures/ideas.json" mac_ideas
  run_phase "$apps_dir/uitests/fixtures/chat-reply.json" mac_permissions
  run_pairing mac_pairing
  run_phase "$apps_dir/uitests/fixtures/chat-reply.json" mac_offline
  run_phase "$apps_dir/uitests/fixtures/chat-reply.json" mac_offline_live
  run_phase "$apps_dir/uitests/fixtures/chat-reply.json" mac_recover
  mac_stopped
fi

if [ "$run_ios" -eq 1 ]; then
  if ! wait "$boot_pid"; then
    cat "$boot_log" >&2
    exit 1
  fi
  boot_pid=""
  run_phase "$apps_dir/uitests/fixtures/chat-reply.json" ios_chat
  run_approvals 120 ios_approvals_act
  run_approvals 12 ios_approvals_expire
  run_phase "$apps_dir/uitests/fixtures/ideas.json" ios_ideas
  run_phase "$apps_dir/uitests/fixtures/chat-reply.json" ios_permissions
  run_phase "$apps_dir/uitests/fixtures/chat-reply.json" ios_recover
fi
