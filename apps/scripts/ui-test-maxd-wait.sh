# Wait for a started e2e maxd on a real clock deadline, and say why the wait
# ended. Sourced by e2e-maxd.sh and run-ui-tests.sh; POSIX sh.
#
# The wait used to count sleeps (100 x 0.2 s, 120 x 0.5 s), so on a loaded
# runner it gave up after 65 s of real time on a maxd that was still
# starting, and it said maxd had exited when it had not (task 475). Both
# waits are now deadline checks against the clock, and "exited" is printed
# only when the process is gone.

# maxd_output_tail <log-file>: print the last lines of a start's log, so the
# failure names what maxd said before it was killed.
maxd_output_tail() {
  if [ -s "$1" ]; then
    echo "last lines of $1:" >&2
    tail -n 20 "$1" >&2
  else
    echo "$1 is empty: maxd printed nothing before the wait ended" >&2
  fi
}

# wait_for_maxd <pid> <seconds> <log-file> <check-command...>: return 0 as
# soon as the check command succeeds, and 1 when the process is gone or the
# deadline passes. The message says which, and after how many seconds.
wait_for_maxd() {
  wait_pid=$1
  wait_seconds=$2
  wait_log=$3
  shift 3
  wait_deadline=$(($(date +%s) + wait_seconds))
  while :; do
    if "$@"; then
      return 0
    fi
    if ! kill -0 "$wait_pid" 2>/dev/null; then
      echo "e2e maxd exited before it was ready" >&2
      maxd_output_tail "$wait_log"
      return 1
    fi
    if [ "$(date +%s)" -ge "$wait_deadline" ]; then
      echo "the runner gave up waiting for maxd after $wait_seconds s" >&2
      maxd_output_tail "$wait_log"
      return 1
    fi
    sleep 0.2
  done
}
