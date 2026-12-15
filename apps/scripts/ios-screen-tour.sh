#!/bin/sh
# Run the iOS screen tour and keep one PNG per screen.
#
#   apps/scripts/ios-screen-tour.sh
#
# The iOS mirror of mac-screen-tour.sh (task 299): the tour is a UI test
# (`MaxIOSTourUITests`) against the same scripted maxd the other iOS UI
# tests use, run in Turkish and in English; each run walks every screen
# light and dark. The export is the Mac tour's own
# (mac-screen-tour-export.py): there is no second exporter.
#
# A failing test does not stop the export: the screenshots before the
# failure are the evidence, so the script exports what the result bundle
# holds and then exits with the test's status. The PNGs land in
# UI_TEST_ARTIFACTS_DIR/ios-screen-tour (default
# ${TMPDIR:-/tmp}/max-ui-artifacts), the folder `apps.yml` uploads as the
# `ios-screen-tour` artifact on every run of this script, pass or fail.
#
# Needs Xcode, XcodeGen's Max.xcodeproj (the workflow generates it) and uv;
# nothing may listen on 127.0.0.1:8770/8771, the test maxd's ports.
# MAX_UI_TEST_SIMULATOR picks the iPhone simulator by udid, as in
# run-ui-tests.sh.
set -eu

apps_dir=$(cd "$(dirname "$0")/.." && pwd)
tour_dir="${UI_TEST_ARTIFACTS_DIR:-${TMPDIR:-/tmp}/max-ui-artifacts}/ios-screen-tour"
work_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-ios-screen-tour.XXXXXX")
data_dir=""
maxd_script=""
status=0

clean_up() {
  stop_maxd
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

# start_maxd: a throwaway maxd on the chat fixture, waited for the way the
# UI phases wait (e2e-maxd.sh prints the data directory once it answered).
start_maxd() {
  data_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-ios-screen-tour-data.XXXXXX")
  ready_file="$data_dir.ready"
  "$apps_dir/scripts/e2e-maxd.sh" \
    "$apps_dir/uitests/fixtures/chat-reply.json" "$data_dir" >"$ready_file" 2>&1 &
  maxd_script=$!
  deadline=$(( $(date +%s) + ${MAX_E2E_START_SECONDS:-90} + 10 ))
  while [ ! -s "$ready_file" ]; do
    if ! kill -0 "$maxd_script" 2>/dev/null; then
      echo "the iOS screen tour's maxd exited before it was ready:" >&2
      cat "$ready_file" >&2
      exit 1
    fi
    if [ "$(date +%s)" -ge "$deadline" ]; then
      echo "the iOS screen tour's maxd was not ready in time:" >&2
      cat "$ready_file" >&2
      exit 1
    fi
    sleep 0.5
  done
  TEST_RUNNER_MAX_DATA_DIR=$data_dir
  export TEST_RUNNER_MAX_DATA_DIR
}

# run_tour <language>: one xcodebuild run of the tour in that language,
# against its own maxd. Its attachments are exported even when the test
# fails; the status is kept.
run_tour() {
  run_dir="$work_dir/$1"
  mkdir -p "$run_dir"
  start_maxd
  TEST_RUNNER_MAX_E2E_TOUR=ios
  TEST_RUNNER_MAX_E2E_TOUR_LANGUAGE=$1
  export TEST_RUNNER_MAX_E2E_TOUR TEST_RUNNER_MAX_E2E_TOUR_LANGUAGE
  run_status=0
  xcodebuild test-without-building \
    -project Max.xcodeproj -scheme MaxIOS \
    -destination "$ios_destination" \
    -resultBundlePath "$run_dir/tour.xcresult" \
    -only-testing:MaxIOSUITests/MaxIOSTourUITests \
    >"$run_dir/xcodebuild.log" 2>&1 || run_status=$?
  if [ "$run_status" -ne 0 ]; then
    echo "=== the iOS screen tour failed ($1); the log is in $run_dir/xcodebuild.log" >&2
    tail -40 "$run_dir/xcodebuild.log" >&2 || true
    status=$run_status
  fi
  stop_maxd
  if [ -d "$run_dir/tour.xcresult" ]; then
    if ! xcrun xcresulttool export attachments \
      --path "$run_dir/tour.xcresult" --output-path "$run_dir/attachments" >/dev/null 2>&1; then
      echo "=== could not export the attachments ($1)" >&2
      status=1
    elif [ -f "$run_dir/attachments/manifest.json" ]; then
      python3 "$apps_dir/scripts/mac-screen-tour-export.py" \
        "$run_dir/attachments/manifest.json" "$run_dir/attachments" "$tour_dir" ||
        status=1
    else
      echo "=== the export ($1) wrote no manifest" >&2
      status=1
    fi
  else
    echo "=== the iOS screen tour ($1) wrote no result bundle" >&2
    status=1
  fi
}

if port_in_use 8770 || port_in_use 8771; then
  echo "refusing to run: something listens on 127.0.0.1:8770 or 8771" >&2
  exit 1
fi

# The newest available iPhone simulator, as run-ui-tests.sh picks it.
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

rm -rf "$tour_dir"
mkdir -p "$tour_dir"
cd "$apps_dir"

xcodebuild build-for-testing \
  -project Max.xcodeproj -scheme MaxIOS \
  -destination "$ios_destination" ||
  { echo "could not build the iOS scheme for testing" >&2; exit 1; }

run_tour tr
run_tour en

if [ "$status" -eq 0 ] && [ -z "$(ls -A "$tour_dir")" ]; then
  echo "the tour passed but kept no screenshot; the attachments were not exported" >&2
  status=1
fi

echo "=== the iOS screen tour is in $tour_dir" >&2
exit "$status"
