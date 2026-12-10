#!/bin/sh
# Run the Mac and iOS XCUITest suites against a throwaway maxd with the
# scripted provider. Usage, from anywhere: apps/scripts/run-ui-tests.sh
#
# Needs Xcode, XcodeGen's generated Max.xcodeproj, uv, and nothing listening
# on 127.0.0.1:8770/8771. The Mac suite needs Automation Mode; on a personal
# Mac the first run asks for the owner's password.
set -eu

apps_dir=$(cd "$(dirname "$0")/.." && pwd)
data_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-ui.XXXXXX")
ready_file="$data_dir.ready"

"$apps_dir/scripts/e2e-maxd.sh" "$apps_dir/uitests/fixtures/chat-reply.json" "$data_dir" >"$ready_file" &
maxd_script=$!

cleanup() {
  kill "$maxd_script" 2>/dev/null || true
  wait "$maxd_script" 2>/dev/null || true
  rm -rf "$data_dir" "$ready_file"
}
trap cleanup EXIT INT TERM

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
TEST_RUNNER_MAX_DATA_DIR="$data_dir" xcodebuild test \
  -project Max.xcodeproj -scheme MaxMac -destination 'platform=macOS'
TEST_RUNNER_MAX_DATA_DIR="$data_dir" xcodebuild test \
  -project Max.xcodeproj -scheme MaxIOS -destination "platform=iOS Simulator,id=$iphone"
