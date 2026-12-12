#!/bin/sh
# Checks ui-test-phases-record.sh: a failed, unrun, unrecorded or misnamed
# phase must fail the summary, and a phase that fails part-way must be
# recorded as failed even though later commands in it would succeed. Also
# checks ui-test-maxd-wait.sh: a maxd that stays silent gives up after its
# seconds with the tail of its log, and one that is gone says it exited.
# Also checks ui-test-failed-artifacts.sh: a failed phase keeps its app log,
# maxd log and diagnostics with the device token redacted, a passing phase
# keeps nothing, and the summary names a failed phase's folder.
# Also checks ui-test-launch-retry.sh: a refused Simulator launch is retried a
# bounded number of times, and a run in which a test started never is.
# Runs no UI test and starts nothing. Usage: apps/scripts/test-ui-test-phases-record.sh
set -eu

scripts_dir=$(cd "$(dirname "$0")" && pwd)
. "$scripts_dir/ui-test-phases-record.sh"
. "$scripts_dir/ui-test-maxd-wait.sh"
. "$scripts_dir/ui-test-failed-artifacts.sh"
. "$scripts_dir/ui-test-launch-retry.sh"

work=$(mktemp -d "${TMPDIR:-/tmp}/ui-phases-check.XXXXXX")
trap 'rm -rf "$work"' EXIT
cleanups="$work/cleanups"
: >"$cleanups"
failures=0

# The cleanup each phase's subshell runs on exit; counted to prove it runs.
phase_cleanup() {
  echo cleanup >>"$cleanups"
}

# check <description> <expected: pass|fail> <results-file> <planned>
check() {
  if summarise_phases "$3" "$4" >/dev/null; then got=pass; else got=fail; fi
  if [ "$got" = "$2" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: summary said $got, expected $2"
    failures=$((failures + 1))
  fi
}

# check_outcome <description> <results-file> <name> <expected-outcome>
check_outcome() {
  got=$(awk -F '\t' -v name="$3" '$1 == name { print $2 }' "$2")
  if [ "$got" = "$4" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: recorded '$got', expected '$4'"
    failures=$((failures + 1))
  fi
}

passing_then_failing() {
  false
  true
}

exits_from_a_helper() {
  exit 1
}

all="$work/all-passed"
: >"$all"
run_recorded_phase "$all" "" one true
run_recorded_phase "$all" "" two true
check "every planned phase passed" pass "$all" 2
check "a planned phase was never recorded" fail "$all" 3
: >"$work/empty"
check "no phase was planned" fail "$work/empty" 0

mixed="$work/mixed"
: >"$mixed"
run_recorded_phase "$mixed" "" first true
run_recorded_phase "$mixed" "" midway passing_then_failing
run_recorded_phase "$mixed" "" helper exits_from_a_helper
run_recorded_phase "$mixed" "" after true
run_recorded_phase "$mixed" "the build" blocked true
check_outcome "a command failing before a passing one fails its phase" "$mixed" midway failed
check_outcome "a helper's exit fails its phase" "$mixed" helper failed
check_outcome "the phase after a failed one still runs" "$mixed" after passed
check_outcome "a blocked phase is not run" "$mixed" blocked not-run
check "a failed or unrun phase fails the run" fail "$mixed" 5

blocker=$(failed_step "$mixed" first)
check_blocker() {
  if [ "$2" = "$3" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: blocker '$2', expected '$3'"
    failures=$((failures + 1))
  fi
}
check_blocker "a passed step blocks nothing" "$blocker" ""
check_blocker "a failed step blocks" "$(failed_step "$mixed" midway)" midway
check_blocker "an unrecorded step blocks" "$(failed_step "$mixed" missing)" missing

unrun="$work/unrun"
: >"$unrun"
run_recorded_phase "$unrun" "" only true
run_recorded_phase "$unrun" "the boot" skipped true
check "a not-run phase alone fails the run" fail "$unrun" 2

odd="$work/odd"
printf 'one\tpassed\t\ntwo\tPassed\t\n' >"$odd"
check "an outcome other than exactly 'passed' fails" fail "$odd" 2

twice="$work/twice"
printf 'one\tpassed\t\none\tpassed\t\n' >"$twice"
check "one phase recorded twice does not stand in for another" fail "$twice" 2

# The start wait: a maxd that never answers must fail on its deadline with
# the wait message and the tail of its log, and a maxd that is gone must say
# it exited, never that the wait gave up.
check_text() {
  case_description=$1
  case_output=$2
  case_wanted=$3
  case_unwanted=$4
  if printf '%s' "$case_output" | grep -F -q "$case_wanted" &&
    ! printf '%s' "$case_output" | grep -F -q "$case_unwanted"; then
    echo "ok   $case_description"
  else
    echo "FAIL $case_description: output was: $case_output"
    failures=$((failures + 1))
  fi
}

check_status() {
  if [ "$2" -eq "$3" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: status $2, expected $3"
    failures=$((failures + 1))
  fi
}

printf 'maxd: starting\n' >"$work/slow.log"
slow_output=$(wait_for_maxd $$ 1 "$work/slow.log" false 2>&1) && slow_status=0 || slow_status=$?
check_status "a maxd that never answers fails the wait" "$slow_status" 1
check_text "the wait says the runner gave up and after how many seconds" \
  "$slow_output" "gave up waiting for maxd after 1 s" "exited"
check_text "the wait prints the tail of maxd's log" \
  "$slow_output" "maxd: starting" "exited"

(exit 0) &
gone_pid=$!
wait "$gone_pid" || true
: >"$work/gone.log"
gone_output=$(wait_for_maxd "$gone_pid" 5 "$work/gone.log" false 2>&1) && gone_status=0 || gone_status=$?
check_status "a maxd that is gone fails the wait" "$gone_status" 1
check_text "a maxd that is gone is said to have exited" \
  "$gone_output" "e2e maxd exited before it was ready" "gave up"
check_text "an empty log is named as empty" \
  "$gone_output" "maxd printed nothing" "gave up"

# Round 2, finding 3: the success path, a check slower than the sleep step,
# and a failing check that must use its whole deadline. Without these a
# deadline that counts sleeps, a success branch that returns 1 and a check
# that never runs all pass the rest of this file.
check_empty() {
  if [ -z "$2" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: printed: $2"
    failures=$((failures + 1))
  fi
}

success_output=$(wait_for_maxd $$ 5 "$work/slow.log" true 2>&1) && success_status=0 || success_status=$?
check_status "a check that passes makes the wait return 0" "$success_status" 0
check_empty "a passing wait prints nothing" "$success_output"

# The phase runner's wait has the same success path (re-check 2, finding 3).
outer_success=$(wait_for_start_script $$ 5 "$work/slow.log" true 2>&1) && outer_status=0 || outer_status=$?
check_status "a check that passes makes the outer wait return 0" "$outer_status" 0
check_empty "a passing outer wait prints nothing" "$outer_success"

sleeping_check() {
  sleep 1
  false
}

slow_start=$(date +%s)
slower_output=$(wait_for_maxd $$ 2 "$work/slow.log" sleeping_check 2>&1) && slower_status=0 || slower_status=$?
slow_elapsed=$(($(date +%s) - slow_start))
check_status "a check that overruns the deadline still fails the wait" "$slower_status" 1
if [ "$slow_elapsed" -le 4 ]; then
  echo "ok   a slow check still gives up by the clock (${slow_elapsed} s)"
else
  echo "FAIL a slow check gave up after $slow_elapsed s, expected 4 or fewer: $slower_output"
  failures=$((failures + 1))
fi

# 3 s, and at least 2 of them spent waiting: a wait that ignores its seconds
# argument and always uses one second ends inside 1 s and is caught here.
deadline_start=$(date +%s)
wait_for_maxd $$ 3 "$work/slow.log" false >/dev/null 2>&1 || true
deadline_elapsed=$(($(date +%s) - deadline_start))
if [ "$deadline_elapsed" -ge 2 ]; then
  echo "ok   a failing check uses its seconds (${deadline_elapsed} s)"
else
  echo "FAIL a failing check returned after $deadline_elapsed s, expected 2 or more"
  failures=$((failures + 1))
fi

# Finding 4: a log that was never written is named as missing, not as empty,
# and the outer wait leaves the tail to the start script that printed it.
missing_output=$(wait_for_maxd $$ 1 "$work/missing.log" false 2>&1) && missing_status=0 || missing_status=$?
check_status "a wait with no log still fails" "$missing_status" 1
check_text "a log that was never written is named as missing" \
  "$missing_output" "was never written" "is empty"

# The outer wait runs in this shell, not in a substitution, as the phases run
# it: whatever it leaves set is still set for the start script's wait after
# it, here and in a child.
wait_for_start_script "$gone_pid" 5 "$work/slow.log" false >"$work/outer.out" 2>&1 || true
check_text "the outer wait leaves maxd's log to the start script" \
  "$(cat "$work/outer.out")" "printed above" "last lines of"

after_output=$(wait_for_maxd "$gone_pid" 5 "$work/slow.log" false 2>&1) || true
check_text "the start script's wait after an outer wait still prints the log" \
  "$after_output" "maxd: starting" "printed above"

child_output=$(sh -c '. "$1"; wait_for_maxd "$2" 5 "$3" false' sh \
  "$scripts_dir/ui-test-maxd-wait.sh" "$gone_pid" "$work/slow.log" 2>&1) || true
check_text "a start script started after an outer wait still prints the log" \
  "$child_output" "maxd: starting" "printed above"

outer_late=$(wait_for_start_script $$ 1 "$work/slow.log" false 2>&1) || true
check_text "an outer wait that runs out of time prints the log itself" \
  "$outer_late" "maxd: starting" "printed above"

# What a failed phase keeps (task 477): its app log, the app's diagnostics
# trail and maxd's log, and never the test maxd's device token. The plain
# capture functions are replaced here because `log` and the apps exist only
# on a Mac; everything a run can break stays under test.
UI_TEST_ARTIFACTS_DIR="$work/artifacts"
export UI_TEST_ARTIFACTS_DIR
app_log_to() { printf 'GET /v1/policy with token %s\n' "${test_token:-none}" >"$1"; }
app_diagnostics_to() { printf '{"kind":"http","error_code":"url_-1005"}\n' >"$1"; }
test_token=token-abc123
data_dir="$work/phase-data"
mkdir -p "$data_dir"
printf 'token-abc123\n' >"$data_dir/local-device-token"
printf 'maxd: starting\n' >"$data_dir/maxd.log"

check_file() {
  if [ -f "$2" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: $2 is missing"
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

start_phase_artifacts failed-phase
collect_phase_artifacts
finish_phase_artifacts failed-phase failed 2>/dev/null
kept="$work/artifacts/failed-phase"
check_file "a failed phase keeps maxd's log" "$kept/maxd.log"
check_file "a failed phase keeps the app's log" "$kept/app.log"
check_file "a failed phase keeps the app's diagnostics" "$kept/app-diagnostics.json"
check_text "the kept app log holds no device token" \
  "$(cat "$kept/app.log")" "[redacted]" "token-abc123"

start_phase_artifacts passed-phase
collect_phase_artifacts
finish_phase_artifacts passed-phase passed
check_absent "a passing phase keeps nothing" "$work/artifacts/passed-phase"

artifacts_summary="$work/artifact-summary"
printf 'failed-phase\tfailed\tstatus 65\npassed-phase\tpassed\t\n' >"$artifacts_summary"
check_text "the summary names a failed phase's folder" \
  "$(summarise_phases "$artifacts_summary" 2 2>&1)" \
  "; artifacts: $work/artifacts/failed-phase" "artifacts: $work/artifacts/passed-phase"

keeps_a_file() {
  printf 'run log\n' >"$phase_artifacts/run.log"
  false
}

drops_a_file() {
  printf 'run log\n' >"$phase_artifacts/run.log"
  true
}

artifacts_run="$work/artifacts-run"
: >"$artifacts_run"
run_recorded_phase "$artifacts_run" "" kept keeps_a_file
run_recorded_phase "$artifacts_run" "" dropped drops_a_file
check_file "a failed phase's folder is kept" "$work/artifacts/kept/run.log"
check_absent "a passing phase's folder is removed" "$work/artifacts/dropped"

# Task 467: a refused Simulator launch is retried a bounded number of times,
# and a run in which a test started is never retried. `xcodebuild` is a shell
# function here, so no Xcode and no simulator are needed.
check_contains() {
  if printf '%s' "$2" | grep -F -q "$3"; then
    echo "ok   $1"
  else
    echo "FAIL $1: output was: $2"
    failures=$((failures + 1))
  fi
}

phase_name=retry-check
phase_artifacts="$work/artifacts/retry-check"
mkdir -p "$phase_artifacts"
launch_attempts=3
launch_wait_seconds=0
refusals_left_file="$work/refusals-left"
attempts_file="$work/attempts"

refusal_text() {
  printf 'iOSSimulator: Failed to launch app with identifier: dev.senoldogan.max.uitests.ios.xctrunner\n'
  printf 'FBSOpenApplicationServiceErrorDomain Code=1\n'
  printf 'The request was denied by service delegate (SBMainWorkspace) for reason: Busy ("Application failed preflight checks").\n'
}

fake_xcodebuild() {
  printf 'attempt\n' >>"$attempts_file"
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
    *)
      printf 'xcodebuild: error: the build failed\n'
      return 65
      ;;
  esac
}

xcodebuild() { fake_xcodebuild "$@"; }

retry_case() {
  : >"$attempts_file"
  printf '%s' "$2" >"$refusals_left_file"
  fake_mode=$3
  retry_output=$(run_test_attempts MaxIOS 'platform=iOS Simulator,id=fake' 2>&1) && retry_status=0 || retry_status=$?
  retry_attempts=$(wc -l <"$attempts_file" | tr -d ' ')
}

retry_case "two refusals then a pass" 2 pass
check_status "a refused launch is retried until the run passes" "$retry_status" 0
check_status "two refusals cost three attempts" "$retry_attempts" 3
check_contains "each refusal is one warning line naming the phase" \
  "$retry_output" "ui test phase retry-check: attempt 1 of 3"
check_contains "the warning names the Simulator's own error" \
  "$retry_output" "Application failed preflight checks"
check_status "the refusals are remembered for the phase record" \
  "$(cat "$phase_artifacts/launch-refusals")" 2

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

# The phase record carries the count into the results file.
refuses_twice() {
  remember_refusals 2
  false
}

recorded_run="$work/retry-record"
: >"$recorded_run"
run_recorded_phase "$recorded_run" "" noted refuses_twice 2>/dev/null
check_contains "the results file carries the refusal count" \
  "$(cat "$recorded_run")" "after 2 launch refusal(s)"

ran=$(wc -l <"$cleanups" | tr -d ' ')
if [ "$ran" -eq 10 ]; then
  echo "ok   every phase that ran ran its cleanup"
else
  echo "FAIL cleanup ran $ran times, expected 10"
  failures=$((failures + 1))
fi

[ "$failures" -eq 0 ]
