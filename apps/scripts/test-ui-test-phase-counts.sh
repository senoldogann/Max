#!/bin/sh
# Checks that MAC_PHASE_COUNT and IOS_PHASE_COUNT in run-ui-tests-phases.sh
# name as many phases as run_mac_phases and run_ios_phases record in a normal
# run (the cadence-only branch excluded). The summary requires the recorded
# count to equal the planned one, so a phase added without its count turns a
# passing run red (found by dot's audit of #1032, which added the long-chat
# phases and left both counts as they were).
# Runs no UI test and starts nothing. Usage: apps/scripts/test-ui-test-phase-counts.sh
set -eu

scripts_dir=$(cd "$(dirname "$0")" && pwd)
phases="$scripts_dir/run-ui-tests-phases.sh"
failures=0

# The unique phase names one function records outside its cadence-only branch.
recorded_names() {
  awk -v fn="$1" '
    $0 ~ "^" fn "\\(\\)" { inside = 1; next }
    inside && /^}/ { inside = 0 }
    inside && /MAX_UI_CADENCE_ONLY/ { cadence = 1 }
    inside && cadence && /^  fi$/ { cadence = 0; next }
    inside && !cadence { print }
  ' "$phases" |
    grep -oE '(run_recorded_phase "\$phase_results" "[^"]*"|record_phase "\$phase_results") [a-z0-9-]+' |
    awk '{ print $NF }' | sort -u
}

# The first value a count variable is given: the normal run's count.
planned_count() {
  grep -m1 -E "^$1=[0-9]+$" "$phases" | cut -d= -f2
}

check() {
  label=$1
  fn=$2
  variable=$3
  names=$(recorded_names "$fn")
  recorded=$(printf '%s\n' "$names" | grep -c .)
  planned=$(planned_count "$variable")
  if [ "$recorded" -eq "$planned" ]; then
    echo "ok   $label: $variable=$planned matches the $recorded recorded phases"
  else
    echo "FAIL $label: $variable=$planned, but $fn records $recorded phases:"
    printf '       %s\n' $names
    failures=$((failures + 1))
  fi
}

check "Mac" run_mac_phases MAC_PHASE_COUNT
check "iOS" run_ios_phases IOS_PHASE_COUNT

[ "$failures" -eq 0 ]
