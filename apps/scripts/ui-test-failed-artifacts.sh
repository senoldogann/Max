# Keep the app's own log, the test result bundle and maxd's output of a UI
# test phase, so a failed phase on CI can be explained later; a passing phase
# keeps nothing. Sourced by run-ui-tests.sh after the phase recorder, whose
# no-op hooks these functions replace; POSIX sh.
#
# UI_TEST_ARTIFACTS_DIR (default ${TMPDIR:-/tmp}/max-ui-artifacts) holds one
# folder per phase, and the workflow uploads it when the job fails or is
# cancelled. Nothing here fails a phase: a collection that goes wrong says so,
# and the phase keeps its own outcome (task 477 round 2, finding 5).
#
# The test maxd's device token is redacted from every kept file, subfolders
# included, and a result bundle that holds it is deleted whole, so "redacted
# from everything kept" is true as the run claims (finding 6).

phase_artifacts=""
phase_collected=""
phase_started=""

# artifacts_root_dir: where this run's phase folders go.
artifacts_root_dir() {
  printf '%s' "${UI_TEST_ARTIFACTS_DIR:-${TMPDIR:-/tmp}/max-ui-artifacts}"
}

# start_phase_artifacts <name>: the folder this phase's run bundles and
# collected files go to. An earlier run's folder of the same name is dropped,
# so a kept folder is always this run's. The phase's start time is kept for
# the app log's window (finding 9).
start_phase_artifacts() {
  phase_artifacts="$(artifacts_root_dir)/$1"
  phase_collected=""
  phase_started=$(date '+%Y-%m-%d %H:%M:%S')
  rm -rf "$phase_artifacts"
  if ! mkdir -p "$phase_artifacts"; then
    echo "could not make the artifact folder $phase_artifacts" >&2
    phase_artifacts=""
  fi
}

# phase_token: the local device token of the phase's maxd, read while its
# data directory still exists, so the collection can redact it.
phase_token() {
  if [ -n "${data_dir:-}" ] && [ -s "$data_dir/local-device-token" ]; then
    cat "$data_dir/local-device-token"
  fi
}

# collect_phase_artifacts: keep maxd's log and the app's own log beside the
# run bundles. A phase that failed calls it before maxd stops; it collects
# once per phase, and a second call does nothing. It always returns 0: a
# redaction that fails drops the kept logs and warns (finding 5).
collect_phase_artifacts() {
  [ -n "${phase_artifacts:-}" ] || return 0
  [ -z "$phase_collected" ] || return 0
  phase_collected=1
  if [ -n "${data_dir:-}" ] && [ -f "$data_dir/maxd.log" ]; then
    cp "$data_dir/maxd.log" "$phase_artifacts/maxd.log" ||
      echo "could not keep maxd's log in $phase_artifacts" >&2
  fi
  app_log_to "$phase_artifacts/app.log" ||
    echo "could not keep the app's log in $phase_artifacts" >&2
  app_diagnostics_to "$phase_artifacts/app-diagnostics.json" ||
    echo "the app left no diagnostics trail to keep" >&2
  if ! redact_token "$phase_artifacts" "$(phase_token)"; then
    echo "could not redact the device token; dropping the kept logs" >&2
    rm -f "$phase_artifacts"/*.log "$phase_artifacts"/*.json
  fi
  return 0
}

# app_support_dir: the app's own Application Support folder on this run's
# platform; on the Simulator the app keeps it inside its data container.
app_support_dir() {
  if [ "${run_ios:-0}" -eq 1 ]; then
    container=$(xcrun simctl get_app_container "$iphone" dev.senoldogan.max data 2>/dev/null) ||
      return 1
    printf '%s/Library/Application Support/Max' "$container"
  else
    printf '%s/Library/Application Support/Max' "$HOME"
  fi
}

# app_diagnostics_to <file>: the app's diagnostics trail, the one place its
# client writes the error code of a request that never got an answer. The
# apps keep it under Application Support/Max/Diagnostics and write it when
# the connection changes, so a failed write leaves its code there. The Mac
# trail lives in the runner's home, so it can also hold an earlier phase's
# lines; the README says so.
app_diagnostics_to() {
  support=$(app_support_dir) || return 1
  [ -f "$support/Diagnostics/previous.json" ] || return 1
  cp "$support/Diagnostics/previous.json" "$1"
}

# app_log_to <file>: the app's own unified log, cut to its subsystem and to
# this phase's start time, so an earlier phase's lines cannot be read as this
# one's (finding 9). Needs `log` from macOS; without it no file is kept and
# the collection says so.
app_log_to() {
  if [ -n "$phase_started" ]; then
    app_log_window="--start $phase_started"
  else
    app_log_window="--last ${ARTIFACT_LOG_MINUTES:-30}m"
  fi
  if [ "${run_ios:-0}" -eq 1 ]; then
    # shellcheck disable=SC2086 # the window is one argument or two words.
    xcrun simctl spawn "$iphone" log show --style compact $app_log_window \
      --predicate 'subsystem == "dev.senoldogan.max"' >"$1" 2>&1 || {
      rm -f "$1"
      return 1
    }
  else
    log show --style compact $app_log_window \
      --predicate 'subsystem == "dev.senoldogan.max"' >"$1" 2>&1 || {
      rm -f "$1"
      return 1
    }
  fi
}

# redact_token <folder> <token>: replace the test maxd's device token in every
# kept file below <folder>. A result bundle is never rewritten: when one holds
# the token the bundle is deleted whole and the run says how many. The app's
# trail never carries the token, but a log line could, so the collection
# proves the upload holds none (finding 6).
redact_token() {
  [ -n "$2" ] || return 0
  python3 - "$1" "$2" <<'PY'
import os, shutil, sys

folder, token = sys.argv[1], sys.argv[2].encode()


def bundle_of(path, root):
    """The result bundle that holds path, or None."""
    current = path
    while current != root:
        if current.endswith(".xcresult"):
            return current
        current = os.path.dirname(current)
    return None


changed, bundles = 0, set()
for root, _, names in os.walk(folder):
    for name in sorted(names):
        path = os.path.join(root, name)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        data = open(path, "rb").read()
        if token not in data:
            continue
        bundle = bundle_of(path, folder)
        if bundle is not None:
            bundles.add(bundle)
            continue
        open(path, "wb").write(data.replace(token, b"[redacted]"))
        changed += 1
for bundle in sorted(bundles):
    shutil.rmtree(bundle, ignore_errors=True)
print(f"redacted the device token in {changed} kept file(s)")
if bundles:
    print(f"deleted {len(bundles)} result bundle(s) that held the device token")
PY
}

# kept_size_kb <folder>: the size of a folder in kilobytes.
kept_size_kb() {
  du -sk "$1" 2>/dev/null | cut -f1
}

# drop_bundles_over_bound <phase-name>: when this job's kept folders are over
# ARTIFACT_MAX_MB (default 300), the result bundles go first, since a refused
# launch's bundle is the largest member; the run says so (finding 7).
drop_bundles_over_bound() {
  bound_kb=$(( ${ARTIFACT_MAX_MB:-300} * 1024 ))
  root=$(artifacts_root_dir)
  root_kb=$(kept_size_kb "$root")
  [ -n "$root_kb" ] && [ "$root_kb" -gt "$bound_kb" ] || return 0
  dropped=0
  for bundle in "$root"/*/run.*/result.xcresult; do
    [ -d "$bundle" ] || continue
    rm -rf "$bundle"
    dropped=$((dropped + 1))
  done
  echo "=== the kept folders are over ${ARTIFACT_MAX_MB:-300} MB: dropped $dropped result bundle(s), kept the logs" >&2
}

# finish_phase_artifacts <name> <outcome>: only a failed phase with something
# in its folder keeps anything; the run then names the folder and its size.
# The caller is the shell the phase ran in, not the phase's subshell, so the
# folder is found by the phase's name and not by start_phase_artifacts.
finish_phase_artifacts() {
  finish_folder="$(artifacts_root_dir)/$1"
  [ -d "$finish_folder" ] || return 0
  if [ "$2" = "passed" ] || [ -z "$(ls -A "$finish_folder")" ]; then
    rm -rf "$finish_folder"
    return 0
  fi
  drop_bundles_over_bound "$1"
  echo "=== kept $(du -sh "$finish_folder" | cut -f1) for phase $1 in $finish_folder" >&2
}

# phase_artifact_note <name>: the summary's addition for a failed phase: the
# folder the job uploaded.
phase_artifact_note() {
  note_folder="$(artifacts_root_dir)/$1"
  [ -d "$note_folder" ] || return 0
  printf '; artifacts: %s' "$note_folder"
}
