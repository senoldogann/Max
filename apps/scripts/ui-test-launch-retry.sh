# Retry one xcodebuild test run when the Simulator refused to launch the test
# runner. Sourced by run-ui-tests.sh after the phase recorder and the failed
# phase artifacts; POSIX sh.
#
# The Simulator sometimes denies the runner launch with SBMainWorkspace "Busy"
# and "Application failed preflight checks" before a single test runs, while
# the same build passes in the phases around it. That is a failed call to an
# external service, so the same invocation runs again, a bounded number of
# times and with a wait between attempts. A run in which a test started is
# never repeated: a failing test, a crash of the app under test and a build
# failure all stay failures. Only a Simulator destination is retried, so a Mac
# phase that cannot launch for a signing reason is not recorded as a Simulator
# refusal.
#
# UI_TEST_LAUNCH_ATTEMPTS (default 3) and UI_TEST_LAUNCH_WAIT_SECONDS
# (default 15) bound the retries; run-ui-tests.sh validates both. Each refusal
# is added to the phase's folder as it happens, so a phase with two test runs
# sums them and a count survives a job that is killed.

launch_attempts=${UI_TEST_LAUNCH_ATTEMPTS:-3}
launch_wait_seconds=${UI_TEST_LAUNCH_WAIT_SECONDS:-15}
# How long a stopped test process gets to end after its TERM, in seconds,
# before it is killed.
test_stop_seconds=30

# launch_error_line <log>: the Simulator's own line for a refused launch, or
# nothing when the log holds no refusal. The match ignores case: the real line
# is "Application failed preflight checks", with a lowercase f, and the launch
# line uses a capital F.
launch_error_line() {
  grep -i -m 1 -e 'failed preflight checks' -e 'failed to launch app' \
    -e 'FBSOpenApplicationServiceErrorDomain' "$1" 2>/dev/null || true
}

# launch_reason_line <log>: the part of the line that says why the launch was
# denied, such as "for reason: Busy (…)", when the log has one; the error line
# otherwise. The match is cut at its own brackets, because the line carries the
# whole error dump and the warning is one line. The dump can name the reason
# twice on that line, and `-o` prints every match, so only the first is kept.
launch_reason_line() {
  grep -i -o -m 1 'for reason: [^)]*)' "$1" 2>/dev/null | head -n 1 | grep . ||
    launch_error_line "$1"
}

# launch_refused <log>: whether the run ended before any test started, because
# the Simulator refused the runner. A log that mentions a test case is never a
# refusal, whatever its case: something ran, so its result stands.
launch_refused() {
  [ -n "$(launch_error_line "$1")" ] || return 1
  ! grep -qi 'Test Case' "$1" 2>/dev/null
}

# launch_retries_allowed <destination>: only a Simulator refusal is retried. A
# Mac run cannot be refused this way, and retrying one would report a failed
# launch as three refusals.
launch_retries_allowed() {
  case "$1" in
    *'iOS Simulator'*) return 0 ;;
  esac
  return 1
}

# run_with_live_output <log-file> <status-file> <command...>: run the command
# with its output printed as it comes and kept in the log, and write the
# command's own status to the status file (a bare pipeline would report tee's).
# The command runs in the background so its own pid is known: this may run in a
# job that is later killed, and the children of a dead job belong to launchd,
# so the job's pid alone does not reach xcodebuild. The pid file exists only
# while the command runs, so a later stop never signals a pid that has ended.
# `set +e` inside the group: a failing command must still write its status,
# not end the group the caller's `set -e` would otherwise stop.
run_with_live_output() {
  live_log=$1
  live_status=$2
  shift 2
  {
    set +e
    "$@" &
    echo $! >"$live_status.pid"
    wait $!
    echo $? >"$live_status"
    rm -f "$live_status.pid"
  } 2>&1 | tee "$live_log"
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
# the temporary directory.
discard_attempt() {
  [ -n "${phase_artifacts:-}" ] && return 0
  rm -rf "$attempt_dir"
}

# remember_refusals <count>: add the refusals to the phase's folder, so the
# phase record can say how many launches the phase cost. A phase with two test
# runs adds both.
remember_refusals() {
  [ "$1" -gt 0 ] || return 0
  [ -n "${phase_artifacts:-}" ] || return 0
  refusals_total=$1
  refusals_file=$phase_artifacts/launch-refusals
  if [ -f "$refusals_file" ]; then
    refusals_total=$((refusals_total + $(cat "$refusals_file")))
  fi
  # Written whole and then moved, so a kill can never leave an empty count.
  printf '%s' "$refusals_total" >"$refusals_file.tmp" 2>/dev/null &&
    mv -f "$refusals_file.tmp" "$refusals_file" 2>/dev/null || true
}

# stop_pid_file <pid-file>: send TERM to the process the file names, wait for
# it to end, and kill it when it is still there after test_stop_seconds. The
# process is not a child of this shell, so the wait polls instead of waiting;
# it returns as soon as the process is gone. `command sleep` is the real one,
# past any function of that name.
stop_pid_file() {
  stop_pid=$(cat "$1" 2>/dev/null) || return 0
  [ -n "$stop_pid" ] || return 0
  kill "$stop_pid" 2>/dev/null || return 0
  stop_polls=$((test_stop_seconds * 10))
  while kill -0 "$stop_pid" 2>/dev/null; do
    if [ "$stop_polls" -le 0 ]; then
      kill -KILL "$stop_pid" 2>/dev/null || true
      return 0
    fi
    stop_polls=$((stop_polls - 1))
    command sleep 0.1
  done
}

# stop_test_process: stop the phase's test run that is still going, through the
# pid its attempt's status file names. A pid file exists only while its run
# goes, so the newest one is that run, and the stop reaches xcodebuild and not
# only the job that started it.
stop_test_process() {
  [ -n "${phase_artifacts:-}" ] || return 0
  test_pid_file=$(ls -t "$phase_artifacts"/run.*/status.pid 2>/dev/null | head -n 1) || return 0
  [ -n "$test_pid_file" ] || return 0
  stop_pid_file "$test_pid_file"
}

# stop_every_test_process: the same for every phase folder, for the run's own
# interrupt and exit, which do not know the phase that was running.
stop_every_test_process() {
  for every_pid_file in "$(artifacts_root_dir)"/*/run.*/status.pid; do
    [ -f "$every_pid_file" ] || continue
    stop_pid_file "$every_pid_file"
  done
}

# phase_outcome_note <name>: the phase record's addition when the launch was
# refused at least once, on a failed phase and on a phase that passed after
# refusals.
phase_outcome_note() {
  note_file="$(artifacts_root_dir)/$1/launch-refusals"
  [ -f "$note_file" ] || return 0
  printf ' after %s launch refusal(s)' "$(cat "$note_file")"
}

# run_test_attempts <scheme> <destination> [xcodebuild arguments...]: one UI
# test run, repeated while the Simulator refuses the runner. Each attempt gets
# its own folder for its log, its status, its pid and its result bundle, and
# each refusal is one warning line naming the phase and the Simulator's reason.
# Returns the status of the last attempt.
run_test_attempts() {
  attempt_scheme=$1
  attempt_destination=$2
  shift 2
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
      discard_attempt
      return 0
    fi
    if ! launch_refused "$attempt_dir/xcodebuild.log"; then
      discard_attempt
      return "$attempt_status"
    fi
    if ! launch_retries_allowed "$attempt_destination"; then
      echo "=== ui test phase ${phase_name:-?}: $attempt_destination is not a Simulator, so the refused launch is not retried" >&2
      discard_attempt
      break
    fi
    # Counted here, inside the job, and not by the phase's own shell when it
    # stops waiting: whatever kills this job, the count is already written.
    remember_refusals 1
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
  return "$attempt_status"
}
