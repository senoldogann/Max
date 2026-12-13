#!/bin/sh
# Checks ui-test-launch-retry.sh: a refused Simulator launch is retried a
# bounded number of times, a run in which a test started never is, the wait
# between attempts is a real, counted wait, each attempt gets its own result
# bundle path, and the refusal note reaches the phase record on the failed
# path and on the pass path. `xcodebuild` and `sleep` are shell functions
# here, so no Xcode, no simulator and no real wait are needed.
# Runs no UI test and starts nothing. Usage: apps/scripts/test-ui-test-launch-retry.sh
set -eu

scripts_dir=$(cd "$(dirname "$0")" && pwd)
. "$scripts_dir/ui-test-phases-record.sh"
. "$scripts_dir/ui-test-failed-artifacts.sh"
. "$scripts_dir/ui-test-launch-retry.sh"

work=$(mktemp -d "${TMPDIR:-/tmp}/ui-retry-check.XXXXXX")
trap 'rm -rf "$work"' EXIT
failures=0

check_status() {
  if [ "$2" -eq "$3" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: status $2, expected $3"
    failures=$((failures + 1))
  fi
}

check_contains() {
  if printf '%s' "$2" | grep -F -q "$3"; then
    echo "ok   $1"
  else
    echo "FAIL $1: output was: $2"
    failures=$((failures + 1))
  fi
}

check_absent() {
  if [ -e "$2" ]; then
    echo "FAIL $1: $2 is there"
    failures=$((failures + 1))
  else
    echo "ok   $1"
  fi
}

# A phase's EXIT trap: this check starts nothing, so it has nothing to stop.
phase_cleanup() { :; }

artifacts_root_dir() { printf '%s' "$work/artifacts"; }

phase_name=retry-check
phase_artifacts="$work/artifacts/retry-check"
mkdir -p "$phase_artifacts"
launch_attempts=3
launch_wait_seconds=15
refusals_left_file="$work/refusals-left"
attempts_file="$work/attempts"
bundles_file="$work/bundles"
sleeps_file="$work/sleeps"
: >"$bundles_file"
: >"$sleeps_file"

# Every wait is recorded, never slept: the checks are about the code, not
# about the runner's clock (finding 12).
sleep() {
  printf '%s\n' "$1" >>"$sleeps_file"
}

refusal_text() {
  printf 'iOSSimulator: Failed to launch app with identifier: dev.senoldogan.max.uitests.ios.xctrunner\n'
  printf 'FBSOpenApplicationServiceErrorDomain Code=1\n'
  printf 'The request was denied by service delegate (SBMainWorkspace) for reason: Busy ("Application failed preflight checks").\n'
}

fake_xcodebuild() {
  printf 'attempt\n' >>"$attempts_file"
  bundle_next=""
  for argument in "$@"; do
    if [ -n "$bundle_next" ]; then
      printf '%s\n' "$argument" >>"$bundles_file"
      bundle_next=""
    elif [ "$argument" = "-resultBundlePath" ]; then
      bundle_next=1
    fi
  done
  refusals_left=$(cat "$refusals_left_file")
  if [ "$refusals_left" -gt 0 ]; then
    printf '%s' "$((refusals_left - 1))" >"$refusals_left_file"
    refusal_text
    return 65
  fi
  case "$fake_mode" in
    pass)
      printf '** TEST SUCCEEDED **\n'
      return 0
      ;;
    test-failed)
      printf "Test Case '-[MaxIOSUITests.testTightenSendToBlock]' failed (1.2 seconds).\n"
      return 65
      ;;
    test-then-refused)
      # A test started, then a later launch was refused: something ran, so the
      # result stands and the run is never repeated (finding 2).
      printf "Test Case '-[MaxIOSUITests.testTightenSendToBlock]' started.\n"
      refusal_text
      return 65
      ;;
    *)
      printf 'xcodebuild: error: the build failed\n'
      return 65
      ;;
  esac
}

xcodebuild() { fake_xcodebuild "$@"; }

retry_case() {
  : >"$attempts_file"
  : >"$bundles_file"
  : >"$sleeps_file"
  # A fresh phase's folder: the refusals of the case before must not carry.
  rm -f "$phase_artifacts/launch-refusals"
  printf '%s' "$2" >"$refusals_left_file"
  fake_mode=$3
  retry_output=$(run_test_attempts MaxIOS 'platform=iOS Simulator,id=fake' 2>&1) && retry_status=0 || retry_status=$?
  retry_attempts=$(wc -l <"$attempts_file" | tr -d ' ')
  # Only the script's own lines: the fake's log is tee'd into the same output
  # and would otherwise satisfy a check about the warning (finding 8).
  retry_warning=$(printf '%s\n' "$retry_output" | grep '^=== ui test phase' || true)
}

# The real log's preflight line has a lowercase f; the pattern must find it
# on its own, without the other two patterns (finding 8).
printf 'The request was denied for reason: Busy ("Application failed preflight checks").\n' >"$work/preflight.log"
check_contains "the real preflight line alone is a refusal" \
  "$(launch_error_line "$work/preflight.log")" "failed preflight checks"

retry_case "two refusals then a pass" 2 pass
check_status "a refused launch is retried until the run passes" "$retry_status" 0
check_status "two refusals cost three attempts" "$retry_attempts" 3
check_status "two refusals cost two waits" "$(wc -l <"$sleeps_file" | tr -d ' ')" 2
check_contains "the warning names the phase" "$retry_warning" "ui test phase retry-check: attempt 1 of 3"
check_contains "the warning names the Simulator's own reason" "$retry_warning" "reason: Busy"
check_status "the refusals are remembered for the phase record" \
  "$(cat "$phase_artifacts/launch-refusals")" 2
check_status "each attempt gets its own result bundle path" \
  "$(sort -u "$bundles_file" | wc -l | tr -d ' ')" 3

retry_case "the attempts are used up" 9 pass
check_status "a launch that is always refused fails the phase" "$retry_status" 65
check_status "the retries stop at the attempt limit" "$retry_attempts" 3
check_contains "the last message says the attempts are used up" \
  "$retry_output" "the Simulator refused the test runner on all 3 attempts"
check_contains "the phase record says how many launches were refused" \
  "$(phase_outcome_note retry-check)" "after 3 launch refusal(s)"

retry_case "a failing test" 0 test-failed
check_status "a failing test keeps its status" "$retry_status" 65
check_status "a phase in which a test ran is never retried" "$retry_attempts" 1

retry_case "a build failure" 0 build-failed
check_status "a build failure keeps its status" "$retry_status" 65
check_status "a build failure is never retried" "$retry_attempts" 1

retry_case "a test started, then a launch refused" 0 test-then-refused
check_status "a run that started a test keeps its status" "$retry_status" 65
check_status "a run that started a test is never retried" "$retry_attempts" 1

# A phase's two runs add their refusals instead of the last one winning
# (finding 10).
printf '2' >"$phase_artifacts/launch-refusals"
remember_refusals 3
check_status "the refusals of a phase's runs are summed" \
  "$(cat "$phase_artifacts/launch-refusals")" 5
rm -f "$phase_artifacts/launch-refusals"

# A run that keeps nothing must not leave its folder in the temporary
# directory (finding 10).
kept_phase_artifacts=$phase_artifacts
phase_artifacts=""
TMPDIR="$work"
export TMPDIR
retry_case "a run outside a phase folder" 0 pass
check_absent_count=$(ls -d "$work"/run.* 2>/dev/null | wc -l | tr -d ' ' || true)
if [ "$check_absent_count" -eq 0 ]; then
  echo "ok   a run outside the phase folder leaves nothing behind"
else
  echo "FAIL a run outside the phase folder left $check_absent_count folder(s)"
  failures=$((failures + 1))
fi
phase_artifacts=$kept_phase_artifacts

# The phase record carries the count into the results file, on the failed
# path and on the pass path (finding 1).
refuses_twice() {
  remember_refusals 2
  false
}

refuses_once_then_passes() {
  remember_refusals 1
  true
}

recorded_run="$work/retry-record"
: >"$recorded_run"
run_recorded_phase "$recorded_run" "" noted refuses_twice 2>/dev/null
run_recorded_phase "$recorded_run" "" noted-passed refuses_once_then_passes 2>/dev/null
check_contains "the results file carries the failure's refusal count" \
  "$(cat "$recorded_run")" "failed	status 1 after 2 launch refusal(s)"
check_contains "a phase that passed after a refusal says so" \
  "$(cat "$recorded_run")" "noted-passed	passed	after 1 launch refusal(s)"
check_absent "a phase that passed keeps no folder" "$work/artifacts/noted-passed"

[ "$failures" -eq 0 ]
