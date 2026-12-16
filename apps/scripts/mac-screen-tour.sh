#!/bin/sh
# Run the Mac screen tour and keep one PNG per page.
#
#   apps/scripts/mac-screen-tour.sh
#
# The tour is a UI test (`MaxMacTourUITests`) against the same scripted maxd
# the other Mac UI tests use. It takes two passes: the chat fixture for the
# pages (including the pairing sheet and prompt, and the connection screens
# the test-mode fixture pins), and the approvals fixture with
# `MAX_E2E_APPROVALS=1` for the card and the Approvals inspector. Each pass
# runs in English and in Turkish, and each test launches the app light and
# dark, so one run holds every page in four variants.
#
# A failing test does not stop the export: the screenshots of the pages before
# the failure are the evidence, so the script exports what the result bundle
# holds and then exits with the test's status. The PNGs land in
# UI_TEST_ARTIFACTS_DIR/mac-screen-tour (default ${TMPDIR:-/tmp}/max-ui-artifacts),
# the folder `apps.yml` uploads as the `mac-screen-tour` artifact on every run
# of this script, pass or fail.
#
# Needs Xcode, XcodeGen's Max.xcodeproj (the workflow generates it) and uv;
# nothing may listen on 127.0.0.1:8770/8771, the test maxd's ports. macOS only:
# the tour is a Mac UI test, and no Mac UI test runs on the owner's Mac.
set -eu

apps_dir=$(cd "$(dirname "$0")/.." && pwd)
repo_dir=$(cd "$apps_dir/.." && pwd)
tour_dir="${UI_TEST_ARTIFACTS_DIR:-${TMPDIR:-/tmp}/max-ui-artifacts}/mac-screen-tour"
work_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-screen-tour.XXXXXX")
data_dir=""
maxd_script=""
status=0

clean_up() {
  if [ -n "$maxd_script" ]; then
    kill "$maxd_script" 2>/dev/null || true
    wait "$maxd_script" 2>/dev/null || true
    maxd_script=""
  fi
  if [ -n "$data_dir" ]; then
    rm -rf "$data_dir"
    data_dir=""
  fi
  # The result bundles hold every attachment; the PNGs were copied out of them.
  rm -rf "$work_dir"
}
trap clean_up EXIT INT TERM

stop_maxd() {
  if [ -n "$maxd_script" ]; then
    kill "$maxd_script" 2>/dev/null || true
    wait "$maxd_script" 2>/dev/null || true
    maxd_script=""
  fi
  if [ -n "$data_dir" ]; then
    rm -rf "$data_dir"
    data_dir=""
  fi
}

port_in_use() {
  python3 -c '
import socket, sys
with socket.socket() as probe:
    sys.exit(0 if probe.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
' "$1"
}

# start_maxd <fixture>: a throwaway maxd on the fixture, waited for the way the
# UI phases wait (e2e-maxd.sh prints the data directory once it answered).
start_maxd() {
  data_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-screen-tour-data.XXXXXX")
  ready_file="$data_dir.ready"
  "$apps_dir/scripts/e2e-maxd.sh" "$1" "$data_dir" >"$ready_file" 2>&1 &
  maxd_script=$!
  deadline=$(( $(date +%s) + ${MAX_E2E_START_SECONDS:-90} + 10 ))
  while [ ! -s "$ready_file" ]; do
    if ! kill -0 "$maxd_script" 2>/dev/null; then
      echo "the screen tour's maxd exited before it was ready:" >&2
      cat "$ready_file" >&2
      exit 1
    fi
    if [ "$(date +%s)" -ge "$deadline" ]; then
      echo "the screen tour's maxd was not ready in time:" >&2
      cat "$ready_file" >&2
      exit 1
    fi
    sleep 0.5
  done
  TEST_RUNNER_MAX_DATA_DIR=$data_dir
  export TEST_RUNNER_MAX_DATA_DIR
}

# run_tour <phase> <language> <fixture>: one xcodebuild run of the tour's test
# for that phase and language, against its own maxd. Its attachments are
# exported even when the test fails; the status is kept in the run's own file.
run_tour() {
  run_phase=$1
  run_language=$2
  run_dir="$work_dir/$run_phase-$run_language"
  mkdir -p "$run_dir"
  # The pairing prompt stop exchanges a code over the local API; maxd and
  # the test runner need the same pairing windows (task 665). Generous,
  # unlike the pairing phase's short ones: the tour only photographs the
  # prompt and answers Don't pair.
  MAX_PAIRING_CODE_SECONDS=120
  MAX_PAIRING_CONFIRM_SECONDS=120
  TEST_RUNNER_MAX_PAIRING_CODE_SECONDS=$MAX_PAIRING_CODE_SECONDS
  TEST_RUNNER_MAX_PAIRING_CONFIRM_SECONDS=$MAX_PAIRING_CONFIRM_SECONDS
  export MAX_PAIRING_CODE_SECONDS MAX_PAIRING_CONFIRM_SECONDS
  export TEST_RUNNER_MAX_PAIRING_CODE_SECONDS TEST_RUNNER_MAX_PAIRING_CONFIRM_SECONDS
  start_maxd "$3"
  TEST_RUNNER_MAX_E2E_TOUR=$run_phase
  TEST_RUNNER_MAX_E2E_TOUR_LANGUAGE=$run_language
  export TEST_RUNNER_MAX_E2E_TOUR TEST_RUNNER_MAX_E2E_TOUR_LANGUAGE
  if [ "$run_phase" = "approvals" ]; then
    TEST_RUNNER_MAX_E2E_APPROVALS=1
    export TEST_RUNNER_MAX_E2E_APPROVALS
  fi
  run_status=0
  xcodebuild test-without-building \
    -project Max.xcodeproj -scheme MaxMac \
    -destination 'platform=macOS' \
    -resultBundlePath "$run_dir/tour.xcresult" \
    -only-testing:MaxMacUITests/MaxMacTourUITests \
    MAX_DEVELOPMENT_TEAM= MAX_MAC_ENTITLEMENTS= \
    >"$run_dir/xcodebuild.log" 2>&1 || run_status=$?
  if [ "$run_status" -ne 0 ]; then
    echo "=== the screen tour failed in phase $run_phase ($run_language); the log is in $run_dir/xcodebuild.log" >&2
    tail -40 "$run_dir/xcodebuild.log" >&2 || true
    status=$run_status
  fi
  # Export after the run and after maxd stops: the bundle is written when the
  # test session ends, and the data directory goes with its log.
  stop_maxd
  if [ -d "$run_dir/tour.xcresult" ]; then
    if ! xcrun xcresulttool export attachments \
      --path "$run_dir/tour.xcresult" --output-path "$run_dir/attachments" >/dev/null 2>&1; then
      echo "=== could not export the attachments of phase $run_phase ($run_language)" >&2
      status=1
    elif [ -f "$run_dir/attachments/manifest.json" ]; then
      python3 "$apps_dir/scripts/mac-screen-tour-export.py" \
        "$run_dir/attachments/manifest.json" "$run_dir/attachments" "$tour_dir" ||
        status=1
    else
      echo "=== the export of phase $run_phase ($run_language) wrote no manifest" >&2
      status=1
    fi
  else
    echo "=== phase $run_phase ($run_language) wrote no result bundle" >&2
  fi
}

if port_in_use 8770 || port_in_use 8771; then
  echo "refusing to run: something listens on 127.0.0.1:8770 or 8771" >&2
  exit 1
fi

rm -rf "$tour_dir"
mkdir -p "$tour_dir"
cd "$apps_dir"

xcodebuild build-for-testing \
  -project Max.xcodeproj -scheme MaxMac \
  -destination 'platform=macOS' \
  MAX_DEVELOPMENT_TEAM= MAX_MAC_ENTITLEMENTS= ||
  { echo "could not build the Mac scheme for testing" >&2; exit 1; }

run_tour chat en "$apps_dir/uitests/fixtures/chat-reply.json"
run_tour chat tr "$apps_dir/uitests/fixtures/chat-reply.json"
run_tour approvals en "$apps_dir/uitests/fixtures/approvals.json"
run_tour approvals tr "$apps_dir/uitests/fixtures/approvals.json"

if [ "$status" -eq 0 ] && [ -z "$(ls -A "$tour_dir")" ]; then
  echo "the tour passed but kept no screenshot; the attachments were not exported" >&2
  status=1
fi

echo "=== the screen tour is in $tour_dir" >&2
exit "$status"
