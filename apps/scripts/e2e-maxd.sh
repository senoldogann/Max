#!/bin/sh
# Start a throwaway maxd for the XCUITest suites (task 91) and tear it down
# on exit. Usage:
#
#   apps/scripts/e2e-maxd.sh <script.json> [data-dir]
#
# The script file is the scripted provider's JSON (see
# engine/src/maxd/providers/scripted.py). Without a data dir a temporary one
# is created and removed afterwards; with one, it is kept so the test can
# read <data-dir>/local-device-token. The data dir is printed on stdout only
# once our own maxd proves itself: an authenticated GET with the token from
# <data-dir>/local-device-token must succeed, so a foreign maxd already
# listening on 8770/8771 can never be mistaken for ours. If anything already
# listens on either port the script refuses to start at all. maxd's own log
# goes to <data-dir>/maxd.log, and its tail is printed when the start fails.
# The start is bounded by MAX_E2E_START_SECONDS (default 90) on the clock,
# not by a count of sleeps. MAX_PORT and MAX_TAILNET_PORT move both ports
# (default 8770 and 8771; maxd honours MAX_PORT in test mode only), so the
# suites can run beside the owner's maxd. Run it in the background and
# kill it to stop maxd. The offline
# phase kills the pid this script writes to <data-dir>/e2e-maxd.pid (its
# own pid, written only after the port-refusal check above, so it can
# never name a foreign maxd); the trap then stops maxd and keeps the
# data dir. MAX_APPROVAL_TIMEOUT_SECONDS in the environment is passed
# through to maxd (test mode only, task 102's expire flow sets it short).
set -eu

script_file=${1:?usage: e2e-maxd.sh <script.json> [data-dir]}
# maxd starts from engine/, so a relative script path must be made absolute here.
case "$script_file" in
  /*) ;;
  *) script_file="$PWD/$script_file" ;;
esac
repo_root=$(cd "$(dirname "$0")/../.." && pwd)
scripts_dir=$(cd "$(dirname "$0")" && pwd)
. "$scripts_dir/ui-test-maxd-wait.sh"

port_in_use() {
  if command -v lsof >/dev/null 2>&1; then
    [ -n "$(lsof -nP -iTCP:"$1" -sTCP:LISTEN -t 2>/dev/null || true)" ]
    return
  fi
  if command -v ss >/dev/null 2>&1; then
    [ -n "$(ss -H -ltn "sport = :$1" 2>/dev/null || true)" ]
    return
  fi
  # No lsof/ss (some Linux CI images): cannot prove the port free here, but
  # the authenticated readiness check below still refuses a foreign maxd.
  return 1
}

port=${MAX_PORT:-8770}
tailnet_port=${MAX_TAILNET_PORT:-8771}
for listen_port in "$port" "$tailnet_port"; do
  if port_in_use "$listen_port"; then
    echo "refusing to start e2e maxd: something already listens on 127.0.0.1:$listen_port" >&2
    echo "stop the running maxd first; the e2e suites need both ports to themselves" >&2
    exit 1
  fi
done

if [ $# -ge 2 ]; then
  data_dir=$2
  keep_data=1
else
  data_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-e2e.XXXXXX")
  keep_data=0
fi
mkdir -p "$data_dir"
token_file="$data_dir/local-device-token"
echo $$ >"$data_dir/e2e-maxd.pid"

cleanup() {
  if [ -n "${maxd_pid:-}" ]; then
    kill "$maxd_pid" 2>/dev/null || true
    wait "$maxd_pid" 2>/dev/null || true
  fi
  if [ "$keep_data" -eq 0 ]; then
    # The log goes with the data directory, so print it while it is here: a
    # hand run has no other copy of what maxd said.
    if [ -n "${log_file:-}" ] && [ -s "$log_file" ]; then
      echo "=== maxd log of this run" >&2
      cat "$log_file" >&2
    fi
    rm -rf "$data_dir"
  fi
}
# A signal ends the script. With cleanup as the signal's handler the shell
# went back into the start wait afterwards, which then said "exited before it
# was ready" about a start that was interrupted (task 475 re-check 2).
trap cleanup EXIT
trap 'exit 1' INT TERM

cd "$repo_root/engine"
log_file="$data_dir/maxd.log"

# run_maxd <command...>: start maxd in the background with the e2e settings.
# Its output goes to log_file, so a failed start can print the tail.
run_maxd() {
  MAX_TEST_MODE=1 \
  MAX_PROVIDER=scripted \
  MAX_SCRIPTED_PROVIDER_FILE="$script_file" \
  MAX_DATA_DIR="$data_dir" \
  MAX_LOG_DIR="$data_dir/logs" \
  MAX_PORT="$port" \
  MAX_TAILNET_PORT="$tailnet_port" \
    "$@" >>"$log_file" 2>&1 &
  maxd_pid=$!
}

# E2E_MAXD_NO_SYNC=1: run-ui-tests.sh builds the environment once before its
# phases, so maxd must not build it again inside the readiness wait.
if [ "${E2E_MAXD_NO_SYNC:-0}" = "1" ]; then
  run_maxd uv run --no-sync maxd
else
  run_maxd uv run maxd
fi

# maxd_ready: our own maxd answers an authenticated request with the token
# it wrote, so a foreign maxd on the same port can never be mistaken for it.
# Both timeouts are short: a request that hangs would otherwise outlast the
# start deadline, and the cleanup after it (task 475 round 2, finding 2).
maxd_ready() {
  [ -s "$token_file" ] || return 1
  token=$(cat "$token_file")
  [ -n "$token" ] || return 1
  curl -fsS --connect-timeout 2 --max-time 2 \
    -H "Authorization: Bearer $token" \
    -H "X-Max-API: 3" \
    "http://127.0.0.1:$port/v1/conversations" >/dev/null 2>&1
}

wait_for_maxd "$maxd_pid" "${MAX_E2E_START_SECONDS:-90}" "$log_file" maxd_ready || exit 1
echo "$data_dir"
wait "$maxd_pid"
exit $?
