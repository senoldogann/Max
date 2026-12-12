# Keep the app's own log, the test result bundle and maxd's output of a UI
# test phase, so a failed phase on CI can be explained later; a passing phase
# keeps nothing. Sourced by run-ui-tests.sh after the phase recorder, whose
# no-op hooks these functions replace; POSIX sh.
#
# UI_TEST_ARTIFACTS_DIR (default ${TMPDIR:-/tmp}/max-ui-artifacts) holds one
# folder per phase, and the workflow uploads it when the job fails. Nothing
# here fails a phase: a collection that goes wrong says so, and the phase
# keeps its own outcome.

phase_artifacts=""
phase_collected=""

# artifacts_root_dir: where this run's phase folders go.
artifacts_root_dir() {
  printf '%s' "${UI_TEST_ARTIFACTS_DIR:-${TMPDIR:-/tmp}/max-ui-artifacts}"
}

# start_phase_artifacts <name>: the folder this phase's run bundles and
# collected files go to. An earlier run's folder of the same name is dropped,
# so a kept folder is always this run's.
start_phase_artifacts() {
  phase_artifacts="$(artifacts_root_dir)/$1"
  phase_collected=""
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
# run bundles. stop_maxd calls it before it removes the data directory, and
# it collects once per phase; a second call does nothing.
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
  redact_token "$phase_artifacts" "$(phase_token)"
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
# the connection changes, so a failed write leaves its code there.
app_diagnostics_to() {
  support=$(app_support_dir) || return 1
  [ -f "$support/Diagnostics/previous.json" ] || return 1
  cp "$support/Diagnostics/previous.json" "$1"
}

# app_log_to <file>: the app's own unified log, cut to its subsystem and to
# the last ARTIFACT_LOG_MINUTES minutes, so the platform's log does not drown
# it. Needs `log` from macOS; without it no file is kept and the collection
# says so.
app_log_to() {
  minutes=${ARTIFACT_LOG_MINUTES:-30}
  if [ "${run_ios:-0}" -eq 1 ]; then
    xcrun simctl spawn "$iphone" log show --style compact --last "${minutes}m" \
      --predicate 'subsystem == "dev.senoldogan.max"' >"$1" 2>&1 || {
      rm -f "$1"
      return 1
    }
  else
    log show --style compact --last "${minutes}m" \
      --predicate 'subsystem == "dev.senoldogan.max"' >"$1" 2>&1 || {
      rm -f "$1"
      return 1
    }
  fi
}

# redact_token <folder> <token>: replace the test maxd's device token in every
# kept file. The app's trail never carries it, but a log line could, so the
# collection proves the upload holds none and says how many files it changed.
redact_token() {
  [ -n "$2" ] || return 0
  python3 - "$1" "$2" <<'PY'
import os, sys

folder, token = sys.argv[1], sys.argv[2].encode()
changed = 0
for name in sorted(os.listdir(folder)):
    path = os.path.join(folder, name)
    if not os.path.isfile(path):
        continue
    data = open(path, "rb").read()
    if token in data:
        open(path, "wb").write(data.replace(token, b"[redacted]"))
        changed += 1
print(f"redacted the device token in {changed} kept file(s)")
PY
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
  echo "=== kept $(du -sh "$finish_folder" | cut -f1) for phase $1 in $finish_folder" >&2
}

# phase_artifact_note <name>: the summary's addition for a failed phase: the
# folder the job uploaded.
phase_artifact_note() {
  note_folder="$(artifacts_root_dir)/$1"
  [ -d "$note_folder" ] || return 0
  printf '; artifacts: %s' "$note_folder"
}
