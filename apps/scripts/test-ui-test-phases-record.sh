#!/bin/sh
# Checks ui-test-phases-record.sh: a failed, unrun, unrecorded or misnamed
# phase must fail the summary, and a phase that fails part-way must be
# recorded as failed even though later commands in it would succeed. Also
# checks ui-test-maxd-wait.sh: a maxd that stays silent gives up after its
# seconds with the tail of its log, and one that is gone says it exited. And
# ui-test-settings.sh: each numeric setting refuses what the run cannot use.
# The phase artifacts have their own checks in
# test-ui-test-failed-artifacts.sh, and the Simulator launch retry in
# test-ui-test-launch-retry.sh.
# Runs no UI test and starts nothing. Usage: apps/scripts/test-ui-test-phases-record.sh
set -eu

scripts_dir=$(cd "$(dirname "$0")" && pwd)
. "$scripts_dir/ui-test-phases-record.sh"
. "$scripts_dir/ui-test-maxd-wait.sh"
. "$scripts_dir/ui-test-failed-artifacts.sh"
. "$scripts_dir/ui-test-launch-retry.sh"
. "$scripts_dir/ui-test-settings.sh"

work=$(mktemp -d "${TMPDIR:-/tmp}/ui-phases-check.XXXXXX")
trap 'rm -rf "$work"' EXIT
# Any phase folder goes inside the work folder, so the check leaves nothing in
# the temporary directory.
UI_TEST_ARTIFACTS_DIR="$work/artifacts"
export UI_TEST_ARTIFACTS_DIR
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
  if printf '%s' "$case_output" | grep -F -q -e "$case_wanted" &&
    ! printf '%s' "$case_output" | grep -F -q -e "$case_unwanted"; then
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

# The success path, a check slower than the sleep step,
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

# The phase runner's wait has the same success path.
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

# A log that was never written is named as missing, not as empty,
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

# setting_case <expected-status> <name> <value>: the settings check with only
# that setting given, in a child, since a refused value exits.
setting_case() {
  setting_output=$(env MAX_E2E_START_SECONDS= UI_TEST_LAUNCH_ATTEMPTS= \
    UI_TEST_LAUNCH_WAIT_SECONDS= ARTIFACT_MAX_MB= "$2=$3" \
    sh -c '. "$1"; validate_ui_test_settings' sh "$scripts_dir/ui-test-settings.sh" 2>&1) &&
    setting_status=0 || setting_status=$?
  check_status "$2='$3' gives status $1" "$setting_status" "$1"
  if [ "$1" -ne 0 ]; then
    check_text "$2='$3' is refused by name" "$setting_output" "$2" "unrelated"
  fi
}

for setting in MAX_E2E_START_SECONDS UI_TEST_LAUNCH_ATTEMPTS UI_TEST_LAUNCH_WAIT_SECONDS ARTIFACT_MAX_MB; do
  for refused in abc 1.5 07 -1 ' 3' '3 ' 1234567 99999999999999999999; do
    setting_case 2 "$setting" "$refused"
  done
  setting_case 0 "$setting" 999999
  setting_case 0 "$setting" ''
done
setting_case 2 MAX_E2E_START_SECONDS 0
setting_case 2 UI_TEST_LAUNCH_ATTEMPTS 0
setting_case 0 UI_TEST_LAUNCH_WAIT_SECONDS 0
setting_case 0 ARTIFACT_MAX_MB 0
empty_status=$( (validate_whole_number SOME_SETTING '') 2>/dev/null && echo 0 || echo $?)
check_status "an empty value given straight to the check is refused" "$empty_status" 2

# The test-count check: xcodebuild exits 0 when every test XCTSkip, and a run
# that executed nothing is not a pass either. The last summary line of the log
# is the run's own; a missing summary, zero executed, an all-skipped run and
# an expected count that does not match all fail with their reason.
check_summary() {
  summary_description=$1
  summary_log=$2
  summary_expected=$3
  summary_wanted_status=$4
  summary_wanted_text=$5
  summary_output=$(check_ui_test_summary "$summary_log" "$summary_expected" 2>&1) &&
    summary_status=0 || summary_status=$?
  check_status "$summary_description" "$summary_status" "$summary_wanted_status"
  if [ -n "$summary_wanted_text" ]; then
    check_text "$summary_description names the reason" "$summary_output" "$summary_wanted_text" "unexpected"
  fi
}

printf '\t Executed 1 test, with 0 failures (0 unexpected) in 0.1 (0.1) seconds\n' >"$work/sum-one.log"
check_summary "a run that executed its one test passes" "$work/sum-one.log" "" 0 ""
printf 'Executed 3 tests, with 1 test skipped and 0 failures (0 unexpected) in 1.0 seconds\n' >"$work/sum-some.log"
check_summary "a run with some skipped tests passes" "$work/sum-some.log" "" 0 ""
printf 'Executed 3 tests, with 3 tests skipped and 0 failures (0 unexpected) in 1.0 seconds\n' >"$work/sum-all-skipped.log"
check_summary "a run whose every test was skipped fails" "$work/sum-all-skipped.log" "" 1 "every executed test was skipped (3 of 3)"
printf 'Executed 0 tests, with 0 failures (0 unexpected) in 0.0 seconds\n' >"$work/sum-zero.log"
check_summary "a run that executed no test fails" "$work/sum-zero.log" "" 1 "executed no tests"
printf '** TEST SUCCEEDED **\n' >"$work/sum-none.log"
check_summary "a log without a summary fails" "$work/sum-none.log" "" 1 "no 'Executed N tests' summary"
printf 'Executed 5 tests, with 0 failures (0 unexpected) in 5.0 seconds\n' >"$work/sum-five.log"
check_summary "a matching expected count passes" "$work/sum-five.log" 5 0 ""
check_summary "a different executed count fails" "$work/sum-five.log" 4 1 "executed 5 test(s), expected 4"
check_summary "a non-numeric expected count fails" "$work/sum-five.log" four 1 "whole number"
printf 'Executed 2 tests, with 0 failures (0 unexpected) in 2.0 seconds\nExecuted 2 tests, with 2 tests skipped and 0 failures (0 unexpected) in 2.0 seconds\n' >"$work/sum-last-skipped.log"
check_summary "the last summary line decides the run" "$work/sum-last-skipped.log" "" 1 "every executed test was skipped"

ran=$(wc -l <"$cleanups" | tr -d ' ')
if [ "$ran" -eq 7 ]; then
  echo "ok   every phase that ran ran its cleanup"
else
  echo "FAIL cleanup ran $ran times, expected 7"
  failures=$((failures + 1))
fi

[ "$failures" -eq 0 ]
