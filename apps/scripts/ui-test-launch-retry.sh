# Retry one xcodebuild test run when the Simulator refused to launch the test
# runner. Sourced by run-ui-tests.sh after the phase recorder and the failed
# phase artifacts; POSIX sh.
#
# The Simulator sometimes denies the runner launch with SBMainWorkspace "Busy"
# and "Application failed preflight checks" before a single test runs, while
# the same build passes in the phases around it (PR #253, task 467). That is a
# failed call to an external service, so the same invocation runs again, a
# bounded number of times and with a wait between attempts. A run in which a
# test started is never repeated: a failing test, a crash of the app under
# test and a build failure all stay failures.
#
# UI_TEST_LAUNCH_ATTEMPTS (default 3) and UI_TEST_LAUNCH_WAIT_SECONDS
# (default 15) bound the retries. A refusal count is added to the phase's
# folder, so a phase with two test runs sums them (round 2, finding 10).

launch_attempts=${UI_TEST_LAUNCH_ATTEMPTS:-3}
launch_wait_seconds=${UI_TEST_LAUNCH_WAIT_SECONDS:-15}
launch_refusals=0

# launch_error_line <log>: the Simulator's own line for a refused launch, or
# nothing when the log holds no refusal. The match ignores case: the real line
# is "Application failed preflight checks", with a lowercase f (round 2,
# finding 8).
launch_error_line() {
  grep -i -m 1 -e 'failed preflight checks' -e 'failed to launch app' \
    -e 'FBSOpenApplicationServiceErrorDomain' "$1" 2>/dev/null || true
}

# launch_reason_line <log>: the line that says why the launch was denied, such
# as "for reason: Busy", when the log has one; the error line otherwise. The
# warning prints this, not the runner's identifier.
launch_reason_line() {
  grep -i -m 1 'for reason:' "$1" 2>/dev/null || launch_error_line "$1"
}

# launch_refused <log>: whether the run ended before any test started, because
# the Simulator refused the runner. A log that mentions a test case is never a
# refusal, whatever its case: something ran, so its result stands.
launch_refused() {
  [ -n "$(launch_error_line "$1")" ] || return 1
  ! grep -qi 'Test Case' "$1" 2>/dev/null
}

# run_with_live_output <log-file> <status-file> <command...>: run the command
# with its output printed as it comes and kept in the log, and write the
# command's own status to the status file (a bare pipeline would report tee's).
# `set +e` inside the group: a failing command must still write its status,
# not end the group the caller's `set -e` would otherwise stop.
run_with_live_output() {
  live_log=$1
  live_status=$2
  shift 2
  { set +e; "$@"; echo $? >"$live_status"; } 2>&1 | tee "$live_log"
}

# attempt_parent: where one attempt's folder goes: inside the phase's artifact
# folder when the phase keeps one, so its log and result bundle are kept with
# the phase, and in the temporary directory otherwise.
attempt_parent() {
  if [ -n "${phase_artifacts:-}" ]; then
    printf '%s' "$phase_artifacts"
  else
    printf '%s' "${TMPDIR:-/tmp}"
  fi
}

# discard_attempt: remove the attempt's folder when it is not inside the
# phase's folder. A run that keeps nothing must not leave result bundles in
# the temporary directory (round 2, finding 10).
discard_attempt() {
  [ -n "${phase_artifacts:-}" ] && return 0
  rm -rf "$attempt_dir"
}

# remember_refusals <count>: add the refusals to the phase's folder, so the
# phase record can say how many launches the phase cost. A phase with two
# test runs adds both (round 2, finding 10).
remember_refusals() {
  [ "$1" -gt 0 ] || return 0
  [ -n "${phase_artifacts:-}" ] || return 0
  refusals_total=$1
  refusals_file=$phase_artifacts/launch-refusals
  if [ -f "$refusals_file" ]; then
    refusals_total=$((refusals_total + $(cat "$refusals_file")))
  fi
  printf '%s' "$refusals_total" >"$refusals_file" 2>/dev/null || true
}

# phase_outcome_note <name>: the phase record's addition when the launch was
# refused at least once, on a failed phase and on a phase that passed after
# refusals (round 2, finding 1).
phase_outcome_note() {
  note_file="$(artifacts_root_dir)/$1/launch-refusals"
  [ -f "$note_file" ] || return 0
  printf ' after %s launch refusal(s)' "$(cat "$note_file")"
}

# run_test_attempts <scheme> <destination> [xcodebuild arguments...]: one UI
# test run, repeated while the Simulator refuses the runner. Each attempt gets
# its own folder for its log, its status and its result bundle, and each
# refusal is one warning line naming the phase and the Simulator's reason.
# Returns the status of the last attempt.
run_test_attempts() {
  attempt_scheme=$1
  attempt_destination=$2
  shift 2
  launch_refusals=0
  attempt_number=1
  while :; do
    attempt_dir=$(mktemp -d "$(attempt_parent)/run.XXXXXX") || return 1
    run_with_live_output "$attempt_dir/xcodebuild.log" "$attempt_dir/status" \
      xcodebuild test-without-building \
      -project Max.xcodeproj -scheme "$attempt_scheme" \
      -destination "$attempt_destination" \
      -resultBundlePath "$attempt_dir/result.xcresult" "$@"
    attempt_status=$(cat "$attempt_dir/status")
    if [ "$attempt_status" -eq 0 ]; then
      remember_refusals "$launch_refusals"
      discard_attempt
      return 0
    fi
    if ! launch_refused "$attempt_dir/xcodebuild.log"; then
      remember_refusals "$launch_refusals"
      discard_attempt
      return "$attempt_status"
    fi
    launch_refusals=$attempt_number
    if [ "$attempt_number" -ge "$launch_attempts" ]; then
      echo "=== ui test phase ${phase_name:-?}: the Simulator refused the test runner on all $launch_attempts attempts" >&2
      discard_attempt
      break
    fi
    echo "=== ui test phase ${phase_name:-?}: attempt $attempt_number of $launch_attempts, the Simulator refused the test runner ($(launch_reason_line "$attempt_dir/xcodebuild.log")); retrying in $launch_wait_seconds s" >&2
    discard_attempt
    sleep "$launch_wait_seconds"
    attempt_number=$((attempt_number + 1))
  done
  remember_refusals "$launch_refusals"
  return "$attempt_status"
}
