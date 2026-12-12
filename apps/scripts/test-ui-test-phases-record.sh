#!/bin/sh
# Checks ui-test-phases-record.sh: a failed, unrun, unrecorded or misnamed
# phase must fail the summary, and a phase that fails part-way must be
# recorded as failed even though later commands in it would succeed.
# Runs no UI test and starts nothing. Usage: apps/scripts/test-ui-test-phases-record.sh
set -eu

. "$(cd "$(dirname "$0")" && pwd)/ui-test-phases-record.sh"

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

ran=$(wc -l <"$cleanups" | tr -d ' ')
if [ "$ran" -eq 7 ]; then
  echo "ok   every phase that ran ran its cleanup"
else
  echo "FAIL cleanup ran $ran times, expected 7"
  failures=$((failures + 1))
fi

[ "$failures" -eq 0 ]
