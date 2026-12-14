#!/bin/sh
# Checks ui-test-failed-artifacts.sh: a failed phase keeps its app log, its
# diagnostics trail and maxd's log with the device token redacted, a passing
# phase keeps nothing, the app log's window reaches `log show` as one argument
# with its zone, an earlier folder of the same phase name goes at the start,
# collecting twice keeps one copy, the size bound counts megabytes, and a
# redaction that fails uploads nothing but the refusal count. `log` and the
# apps are replaced here, so no Mac and no app are needed.
# Runs no UI test and starts nothing. Usage: apps/scripts/test-ui-test-failed-artifacts.sh
set -eu

scripts_dir=$(cd "$(dirname "$0")" && pwd)
. "$scripts_dir/ui-test-phases-record.sh"
. "$scripts_dir/ui-test-failed-artifacts.sh"

work=$(mktemp -d "${TMPDIR:-/tmp}/ui-artifacts-check.XXXXXX")
trap 'rm -rf "$work"' EXIT
failures=0

# The EXIT trap of every recorded phase's subshell: this check starts nothing.
phase_cleanup() { :; }

UI_TEST_ARTIFACTS_DIR="$work/artifacts"
export UI_TEST_ARTIFACTS_DIR

check_text() {
  if printf '%s' "$2" | grep -F -q -e "$3" &&
    { [ -z "$4" ] || ! printf '%s' "$2" | grep -F -q -e "$4"; }; then
    echo "ok   $1"
  else
    echo "FAIL $1: output was: $2"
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

# `log` records one argument per line, so a time that arrives as two arguments
# is visible as two lines.
log() {
  : >"$work/log-args"
  for log_argument in "$@"; do
    printf '%s\n' "$log_argument" >>"$work/log-args"
  done
}

# An earlier run's folder of the same phase name must not be read as this
# run's.
mkdir -p "$work/artifacts/same-phase"
printf 'an earlier run\n' >"$work/artifacts/same-phase/old.log"
start_phase_artifacts same-phase
check_absent "an earlier folder of the same phase name is cleared at the start" \
  "$work/artifacts/same-phase/old.log"

# The start time carries its zone, in the form `log show` reads: five more
# characters after a whole second.
case "$phase_started" in
  ????-??-??\ ??:??:??[+-][0-9][0-9][0-9][0-9]) zone_ok=1 ;;
  *) zone_ok=0 ;;
esac
if [ "$zone_ok" -eq 1 ]; then
  echo "ok   the phase's start time ends with its zone"
else
  echo "FAIL the start time is '$phase_started', expected a zone offset after it"
  failures=$((failures + 1))
fi

# The window reaches `log show` as `--start` and one time argument. The start
# time holds a space, so an unquoted window would arrive as three words.
phase_started="2026-12-12 10:00:00+0000"
app_log_to "$work/phase.log" || true
check_text "the app log's window starts at the phase's start time" \
  "$(cat "$work/log-args")" "--start" "--last"
check_text "the start time reaches log show as one argument" \
  "$(awk 'previous == "--start" { print; exit } { previous = $0 }' "$work/log-args")" \
  "2026-12-12 10:00:00+0000" ""
if grep -F -x -q -- '2026-12-12' "$work/log-args"; then
  echo "FAIL the start time was split at its space"
  failures=$((failures + 1))
else
  echo "ok   the start time is not split at its space"
fi

# What a failed phase keeps: its app log, the app's diagnostics trail and maxd's
# log, and never the test maxd's device token. The plain capture functions are
# replaced here because `log` and the apps exist only on a Mac; everything a run
# can break stays under test.
app_log_text='GET /v1/policy'
app_log_to() { printf '%s with token %s\n' "$app_log_text" "$test_token" >"$1"; }
app_diagnostics_to() { printf '{"kind":"http","error_code":"url_-1005"}\n' >"$1"; }
test_token=token-abc123
data_dir="$work/phase-data"
mkdir -p "$data_dir"
printf 'token-abc123\n' >"$data_dir/local-device-token"
printf 'maxd: starting\n' >"$data_dir/maxd.log"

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

# A phase collects once: a second call must not copy the app's files again.
start_phase_artifacts twice-collected
collect_phase_artifacts
app_log_text='a later line'
printf 'maxd: starting\nmaxd: ready\n' >"$data_dir/maxd.log"
collect_phase_artifacts
check_text "a phase that collects twice keeps the first copy" \
  "$(cat "$phase_artifacts/app.log")" "GET /v1/policy" "a later line"
check_text "a second collection does not copy maxd's log again" \
  "$(cat "$phase_artifacts/maxd.log")" "maxd: starting" "maxd: ready"

# The redaction walks the subfolders, and a result bundle that holds the token
# is deleted whole instead of rewritten.
mkdir -p "$work/deep/run.aaaa/result.xcresult/Data"
printf 'token-abc123\n' >"$work/deep/run.aaaa/xcodebuild.log"
printf 'token-abc123\n' >"$work/deep/run.aaaa/result.xcresult/Data/info.txt"
redact_token "$work/deep" token-abc123 >/dev/null
check_text "a token in a subfolder is redacted" \
  "$(cat "$work/deep/run.aaaa/xcodebuild.log")" "[redacted]" "token-abc123"
check_absent "a result bundle that held the token is deleted" \
  "$work/deep/run.aaaa/result.xcresult"

# Over the size bound the run drops the result bundles and keeps the logs, and
# says so. The call goes through the phase's finish, so a finish that forgets
# the bound fails here.
mkdir -p "$work/artifacts/big/run.bbbb/result.xcresult"
printf 'run log\n' >"$work/artifacts/big/run.bbbb/xcodebuild.log"
ARTIFACT_MAX_MB=0 finish_phase_artifacts big failed 2>"$work/bound.out"
check_absent "over the size bound the result bundle goes first" \
  "$work/artifacts/big/run.bbbb/result.xcresult"
check_file "over the size bound the log is kept" \
  "$work/artifacts/big/run.bbbb/xcodebuild.log"
check_text "over the size bound the run says so" \
  "$(cat "$work/bound.out")" "dropped 1 result bundle(s)" "expected a failure"

# The bound counts megabytes: 2 MB is over a 1 MB bound and 512 KB is under it,
# whatever unit the arithmetic uses.
mkdir -p "$work/artifacts/units/run.cccc/result.xcresult"
dd if=/dev/zero of="$work/artifacts/units/run.cccc/result.xcresult/Data.bin" \
  bs=1024 count=2048 2>/dev/null
printf 'run log\n' >"$work/artifacts/units/run.cccc/xcodebuild.log"
ARTIFACT_MAX_MB=1 finish_phase_artifacts units failed 2>/dev/null
check_absent "a 2 MB bundle is over a 1 MB bound" \
  "$work/artifacts/units/run.cccc/result.xcresult"
mkdir -p "$work/artifacts/units/run.dddd/result.xcresult"
dd if=/dev/zero of="$work/artifacts/units/run.dddd/result.xcresult/Data.bin" \
  bs=1024 count=512 2>/dev/null
ARTIFACT_MAX_MB=1 finish_phase_artifacts units failed 2>/dev/null
check_file "a 512 KB bundle is under a 1 MB bound" \
  "$work/artifacts/units/run.dddd/result.xcresult/Data.bin"
rm -rf "$work/artifacts/units" "$work/artifacts/big"

# A redaction that fails uploads nothing unsearched: everything in the phase's
# folder goes, except the refusal count the phase record reads, and the
# collection still returns 0 so a passing phase stays passed and a failed
# phase's cleanup runs to its end. Defined last: nothing below needs the real
# one.
redact_token() { return 3; }
start_phase_artifacts redaction-failed
mkdir -p "$phase_artifacts/run.eeee"
: >"$phase_artifacts/run.eeee/xcodebuild.log"
: >"$phase_artifacts/run.eeee/status"
: >"$phase_artifacts/run.eeee/status.pid"
: >"$phase_artifacts/app.log"
: >"$phase_artifacts/app-diagnostics.json"
printf '2' >"$phase_artifacts/launch-refusals"
collect_output=$(collect_phase_artifacts 2>&1) && collect_status=0 || collect_status=$?
check_status "a failed redaction does not fail the collection" "$collect_status" 0
check_absent "a failed redaction drops the kept app log" "$phase_artifacts/app.log"
check_absent "a failed redaction drops the kept diagnostics" \
  "$phase_artifacts/app-diagnostics.json"
check_absent "a failed redaction drops a run's own log" \
  "$phase_artifacts/run.eeee/xcodebuild.log"
check_absent "a failed redaction drops a run's result bundle" \
  "$phase_artifacts/run.eeee"
check_text "a failed redaction keeps the refusal count for the phase record" \
  "$(cat "$phase_artifacts/launch-refusals")" "2" ""
check_text "a failed redaction says what it dropped" "$collect_output" \
  "could not redact the device token" "expected a failure"

[ "$failures" -eq 0 ]
