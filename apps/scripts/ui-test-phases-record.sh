# Run each UI test phase on its own, record how it ended, and summarise.
# Sourced by run-ui-tests.sh and by test-ui-test-phases-record.sh; POSIX sh.
#
# A results file holds one line per phase: <name> TAB <outcome> TAB <note>,
# where the outcome is passed, failed or not-run. Only a line whose outcome
# is exactly "passed" counts as a pass, and the summary fails unless the
# file holds exactly the number of phases the caller planned, so a phase
# that was never recorded, or a misspelt outcome, fails the run.

# record_phase <results-file> <name> <outcome> <note>
record_phase() {
  printf '%s\t%s\t%s\n' "$2" "$3" "$4" >>"$1"
}

# Hooks the caller may replace to keep what a phase wrote: the recorder calls
# them around every phase it runs, and the summary asks the third for the
# folder of a failed one. By default a phase keeps nothing (task 477).
start_phase_artifacts() { :; }
finish_phase_artifacts() { :; }
phase_artifact_note() { :; }
# The phase record's addition for a phase that had to retry a step, such as
# the number of refused Simulator launches it cost. A failed phase and a phase
# that passed after refusals both record it (task 467 round 2, finding 1).
phase_outcome_note() { :; }

# run_recorded_phase <results-file> <blocker> <name> <command...>: run the
# command in a subshell with `set -e` and the caller's `phase_cleanup` as
# its EXIT trap, and record passed or failed by its status. A non-empty
# blocker names a failed step this phase depends on: the phase does not run
# and is recorded as not-run. `set -e` is switched off only around the
# subshell, so a failing phase cannot stop the phases after it; inside the
# subshell it is on, and the subshell is never a condition, where the shell
# would ignore `set -e`.
run_recorded_phase() {
  recorded_file=$1
  recorded_blocker=$2
  recorded_name=$3
  shift 3
  if [ -n "$recorded_blocker" ]; then
    echo "=== UI test phase $recorded_name: not run, because $recorded_blocker failed" >&2
    record_phase "$recorded_file" "$recorded_name" not-run "because $recorded_blocker failed"
    return 0
  fi
  echo "=== UI test phase $recorded_name" >&2
  set +e
  (
    set -e
    trap phase_cleanup EXIT
    # The phase's name, for the messages a phase prints about itself.
    phase_name=$recorded_name
    start_phase_artifacts "$recorded_name"
    "$@"
  )
  recorded_status=$?
  set -e
  if [ "$recorded_status" -eq 0 ]; then
    # The note is read before the folder goes, or a phase that passed after
    # refused launches would lose its count and look clean (finding 1).
    passed_note=$(phase_outcome_note "$recorded_name")
    finish_phase_artifacts "$recorded_name" passed
    record_phase "$recorded_file" "$recorded_name" passed "${passed_note# }"
  else
    echo "=== UI test phase $recorded_name failed with status $recorded_status" >&2
    finish_phase_artifacts "$recorded_name" failed
    record_phase "$recorded_file" "$recorded_name" failed \
      "status $recorded_status$(phase_outcome_note "$recorded_name")"
  fi
}

# failed_step <results-file> <name>: print <name> unless it was recorded as
# passed, for use as the blocker of the phases that depend on it.
failed_step() {
  if ! awk -F '\t' -v name="$2" '$1 == name && $2 == "passed" { found = 1 } END { exit !found }' "$1"; then
    echo "$2"
  fi
}

# summarise_phases <results-file> <planned-count>: print every phase's
# outcome; succeed only when exactly <planned-count> phases, each under its
# own name, were recorded and every one of them passed.
summarise_phases() {
  summary_file=$1
  summary_planned=$2
  summary_total=0
  summary_passed=0
  echo "UI test phases:"
  while IFS="$(printf '\t')" read -r summary_name summary_outcome summary_note; do
    summary_total=$((summary_total + 1))
    if [ "$summary_outcome" = "passed" ]; then
      summary_passed=$((summary_passed + 1))
    fi
    echo "  $summary_outcome  $summary_name${summary_note:+ ($summary_note)}$(phase_artifact_note "$summary_name")"
  done <"$summary_file"
  summary_names=$(cut -f1 "$summary_file" | sort -u | wc -l | tr -d ' ')
  echo "$summary_passed of $summary_planned planned phases passed ($summary_total recorded)."
  [ "$summary_planned" -gt 0 ] && [ "$summary_names" -eq "$summary_total" ] &&
    [ "$summary_total" -eq "$summary_planned" ] && [ "$summary_passed" -eq "$summary_planned" ]
}
