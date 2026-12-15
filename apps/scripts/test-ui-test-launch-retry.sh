#!/bin/sh
# Checks ui-test-launch-retry.sh: a refused Simulator launch is retried a
# bounded number of times, a run in which a test started never is, a Mac
# destination is never retried, the wait between attempts is a real, counted
# wait, each attempt gets its own result bundle path and a pid file that names
# the run while it goes, the refusal count is written before the job can be
# killed, the reason is printed once, a stopped test process is waited for and
# killed when it ignores its TERM, and the refusal note reaches the phase record
# on the failed path and on the pass path. `xcodebuild` and `sleep` are shell
# functions here, so no Xcode, no simulator and no long wait are needed.
# Runs no UI test, and every process it starts is gone when it exits.
# Usage: apps/scripts/test-ui-test-launch-retry.sh
set -eu

scripts_dir=$(cd "$(dirname "$0")" && pwd)
. "$scripts_dir/ui-test-phases-record.sh"
. "$scripts_dir/ui-test-failed-artifacts.sh"
. "$scripts_dir/ui-test-launch-retry.sh"
. "$scripts_dir/run-ui-tests-phases.sh"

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

check_file() {
  if [ -f "$2" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: $2 is missing"
    failures=$((failures + 1))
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

# Every wait is recorded, never slept: the checks are about the code, not about
# the runner's clock.
sleep() {
  printf '%s\n' "$1" >>"$sleeps_file"
}

refusal_text() {
  printf 'iOSSimulator: Failed to launch app with identifier: dev.senoldogan.max.uitests.ios.xctrunner\n'
  printf 'FBSOpenApplicationServiceErrorDomain Code=1\n'
  # The real line names the reason twice: the error dump repeats it.
  printf 'The request was denied by service delegate (SBMainWorkspace) for reason: Busy ("Application failed preflight checks"). (Underlying error: for reason: Busy ("Application failed preflight checks"))\n'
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
      printf 'Test Case %s-[MaxIOSUITests.testExample]%s passed (0.1 seconds).\n' "'" "'"
      printf '\t Executed 1 test, with 0 failures (0 unexpected) in 0.1 (0.1) seconds\n'
      printf '** TEST SUCCEEDED **\n'
      return 0
      ;;
    test-failed)
      printf "Test Case '-[MaxIOSUITests.testTightenSendToBlock]' failed (1.2 seconds).\n"
      return 65
      ;;
    test-then-refused)
      # A test started, then a later launch was refused: something ran, so the
      # result stands and the run is never repeated.
      printf "Test Case '-[MaxIOSUITests.testTightenSendToBlock]' started.\n"
      refusal_text
      return 65
      ;;
    test-passed-then-refused)
      # The same, in the lower case the runner also prints: the refusal text
      # alone must not turn a run that finished a test into a refusal.
      printf "Test case '-[MaxIOSUITests.testTightenSendToBlock]' passed on 'Clone 1' (1.2 seconds).\n"
      refusal_text
      return 65
      ;;
    refuse-then-hang)
      # A run that never ends: used to kill the job between two attempts. exec
      # skips the stub, so the run's pid file names the sleep itself.
      exec sleep 30
      ;;
    *)
      printf 'xcodebuild: error: the build failed\n'
      return 65
      ;;
  esac
}

xcodebuild() { fake_xcodebuild "$@"; }

# wait_for_file <file>: wait up to 10 s for the file to be there and not empty.
wait_for_file() {
  wait_tries=0
  while [ ! -s "$1" ] && [ "$wait_tries" -lt 100 ]; do
    wait_tries=$((wait_tries + 1))
    command sleep 0.1
  done
}

retry_case() {
  : >"$attempts_file"
  : >"$bundles_file"
  : >"$sleeps_file"
  # A fresh phase's folder: the refusals of the case before must not carry.
  if [ -n "$phase_artifacts" ]; then
    rm -f "$phase_artifacts/launch-refusals"
  fi
  printf '%s' "$2" >"$refusals_left_file"
  fake_mode=$3
  case_destination=${4:-'platform=iOS Simulator,id=fake'}
  retry_output=$(run_test_attempts MaxIOS "$case_destination" 2>&1) && retry_status=0 || retry_status=$?
  retry_attempts=$(wc -l <"$attempts_file" | tr -d ' ')
  # Only the script's own lines: the fake's log is tee'd into the same output
  # and would otherwise satisfy a check about the warning.
  retry_warning=$(printf '%s\n' "$retry_output" | grep '^=== ui test phase' || true)
}

# The real log's preflight line has a lowercase f; the pattern must find it on
# its own, without the other two patterns.
printf 'The request was denied for reason: Busy ("Application failed preflight checks").\n' >"$work/preflight.log"
check_contains "the real preflight line alone is a refusal" \
  "$(launch_error_line "$work/preflight.log")" "failed preflight checks"

# The real launch line starts with a capital F, so the match must ignore case.
printf 'iOSSimulator: Failed to launch app with identifier: dev.senoldogan.max.uitests.ios.xctrunner\n' >"$work/launch-failed.log"
check_contains "the real launch line alone is a refusal" \
  "$(launch_error_line "$work/launch-failed.log")" "Failed to launch app"

retry_case "two refusals then a pass" 2 pass
check_status "a refused launch is retried until the run passes" "$retry_status" 0
check_status "two refusals cost three attempts" "$retry_attempts" 3
check_status "two refusals cost two waits" "$(wc -l <"$sleeps_file" | tr -d ' ')" 2
check_contains "the warning names the phase" "$retry_warning" "ui test phase retry-check: attempt 1 of 3"
# The line carries the whole error dump; the warning must print only the
# reason's own brackets.
check_contains "the warning names the Simulator's own reason" "$retry_warning" \
  'the Simulator refused the test runner (for reason: Busy ("Application failed preflight checks")); retrying in 15 s'
check_status "the reason is printed once, on one line" \
  "$(printf '%s\n' "$retry_warning" | grep -c 'for reason')" 2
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

# A run that finished a test in the lower case the runner also prints is a
# finished run too.
retry_case "a passing test line in lower case, then a refusal" 0 test-passed-then-refused
check_status "a lower-case test line keeps the run's status" "$retry_status" 65
check_status "a run with a lower-case test line is never retried" "$retry_attempts" 1

# A Mac phase cannot be refused by the Simulator: one attempt, never three, so
# a signing failure is not recorded as a Simulator refusal.
retry_case "a Mac destination that cannot launch" 9 pass 'platform=macOS'
check_status "a Mac launch failure keeps its status" "$retry_status" 65
check_status "a Mac launch failure is never retried" "$retry_attempts" 1
check_contains "the run says a Mac launch is not retried" "$retry_output" \
  "platform=macOS is not a Simulator"
check_absent "a Mac launch failure is not counted as a refusal" "$phase_artifacts/launch-refusals"

# A phase's two runs add their refusals instead of the last one winning.
printf '2' >"$phase_artifacts/launch-refusals"
remember_refusals 3
check_status "the refusals of a phase's runs are summed" \
  "$(cat "$phase_artifacts/launch-refusals")" 5
rm -f "$phase_artifacts/launch-refusals"

# The count is written from inside the job, at each refusal, so a job that is
# killed in the middle still leaves it for the phase record. Killing the phase's
# own wait would otherwise read a zero.
rm -f "$phase_artifacts/launch-refusals"
printf '1' >"$refusals_left_file"
fake_mode=refuse-then-hang
rm -rf "$phase_artifacts"/run.*
( run_test_attempts MaxIOS 'platform=iOS Simulator,id=fake' >/dev/null 2>&1 ) &
hanging_job=$!
wait_for_file "$phase_artifacts/launch-refusals"
# The second attempt's run is the one that hangs: stopped first, as the phase
# stops it, so neither it nor the job's pipeline outlives this check.
hanging_pid_file=""
wait_tries=0
while [ -z "$hanging_pid_file" ] && [ "$wait_tries" -lt 200 ]; do
  wait_tries=$((wait_tries + 1))
  for candidate in "$phase_artifacts"/run.*/status.pid; do
    [ -s "$candidate" ] && hanging_pid_file=$candidate
  done
  [ -n "$hanging_pid_file" ] || command sleep 0.1
done
stop_test_process
kill -9 "$hanging_job" 2>/dev/null || true
wait "$hanging_job" 2>/dev/null || true
if [ -f "$phase_artifacts/launch-refusals" ]; then
  check_status "the refusal count is written before the job can be killed" \
    "$(cat "$phase_artifacts/launch-refusals")" 1
else
  echo "FAIL the killed job left no refusal count"
  failures=$((failures + 1))
fi
rm -f "$phase_artifacts/launch-refusals"

# The pid file names the command itself while it runs, and is gone once the
# command ended, so a later stop cannot signal a pid that has ended.
run_with_live_output "$work/live.log" "$work/live.status" /bin/sh -c '
  tries=0
  while [ ! -s "$1" ] && [ "$tries" -lt 100 ]; do tries=$((tries + 1)); /bin/sleep 0.05; done
  cat "$1" >"$2" 2>/dev/null
  echo $$ >"$3"' sh "$work/live.status.pid" "$work/pid-seen" "$work/pid-self" >/dev/null
check_status "a pid file written mid-run holds the command's own pid" \
  "$(cat "$work/pid-seen")" "$(cat "$work/pid-self")"
check_absent "the pid file is gone once its command ended" "$work/live.status.pid"
check_status "the command's own status is written" "$(cat "$work/live.status")" 0

# stop_case <seconds> <command...>: run the command as an attempt does, in a
# job, stop it with the given bound, and set stop_status and stop_elapsed.
stop_case() {
  test_stop_seconds=$1
  shift
  rm -rf "$phase_artifacts"/run.*
  mkdir -p "$phase_artifacts/run.stop"
  ( run_with_live_output "$phase_artifacts/run.stop/log" "$phase_artifacts/run.stop/status" "$@" >/dev/null ) &
  stop_job=$!
  wait_for_file "$phase_artifacts/run.stop/status.pid"
  wait_for_file "$work/stop-ready"
  stop_started=$(date +%s)
  stop_test_process
  stop_elapsed=$(($(date +%s) - stop_started))
  wait "$stop_job" || true
  stop_status=$(cat "$phase_artifacts/run.stop/status")
  rm -rf "$phase_artifacts/run.stop" "$work/stop-ready"
}

# A run that ends on its TERM: the stop returns as soon as it is gone.
stop_case 5 /bin/sh -c 'echo ready >"$1"; exec /bin/sleep 30' sh "$work/stop-ready"
check_status "the test run's own process is stopped" "$stop_status" 143
check_status "a run that ends on TERM is not waited for" "$((stop_elapsed <= 2))" 1

# A run that ignores its TERM is killed once its bound is up, not before.
stop_case 2 /bin/sh -c 'trap "" TERM; echo ready >"$1"; exec /bin/sleep 30' sh "$work/stop-ready"
check_status "a run that ignores TERM is killed" "$stop_status" 137
check_status "a run that ignores TERM gets its bound first" \
  "$((stop_elapsed >= 1 && stop_elapsed <= 6))" 1

# A signalled test that ended before signalling leaves no pid for the phase's
# cleanup to stop.
data_dir=$work
stop_signal_listener() { :; }
/bin/sh -c 'exit 3' &
signalled_test=$!
( trap 'printf "%s" "$signalled_test" >"$work/signalled-left"' EXIT; await_signal never ) 2>/dev/null || true
check_status "an ended signalled test is cleared" "$(wc -c <"$work/signalled-left" | tr -d ' ')" 0

# A signalled test that never signals has its test process stopped at the
# deadline, not only its job. The clock passes the deadline at its second
# reading, so the check does not wait for it.
rm -rf "$phase_artifacts"/run.*
mkdir -p "$phase_artifacts/run.late"
( run_with_live_output "$phase_artifacts/run.late/log" "$phase_artifacts/run.late/status" /bin/sleep 30 >/dev/null ) &
signalled_test=$!
wait_for_file "$phase_artifacts/run.late/status.pid"
(
  date() {
    [ -e "$work/clock" ] && echo 99999999999 && return 0
    : >"$work/clock"
    echo 0
  }
  await_signal never
) 2>/dev/null || true
wait "$signalled_test" 2>/dev/null || true
wait_for_file "$phase_artifacts/run.late/status"
check_status "a signalled test past its deadline has its test process stopped" \
  "$(cat "$phase_artifacts/run.late/status" 2>/dev/null || echo 0)" 143
rm -rf "$phase_artifacts/run.late"

# A run that keeps nothing must not leave its folder in the temporary
# directory, neither when it passes nor after its last refusal.
check_leftover_folders() {
  check_leftovers=$(ls -d "$work"/run.* 2>/dev/null | wc -l | tr -d ' ' || true)
  if [ "$check_leftovers" -eq 0 ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: $check_leftovers folder(s) left"
    failures=$((failures + 1))
  fi
}

kept_phase_artifacts=$phase_artifacts
phase_artifacts=""
TMPDIR="$work"
export TMPDIR
retry_case "a run outside a phase folder" 0 pass
check_leftover_folders "a run outside the phase folder leaves nothing behind"
retry_case "a run outside a phase folder whose attempts are used up" 9 pass
check_leftover_folders "a run outside the phase folder leaves nothing after its last refusal"
phase_artifacts=$kept_phase_artifacts

# The phase record carries the count into the results file, on the failed path
# and on the pass path.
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
