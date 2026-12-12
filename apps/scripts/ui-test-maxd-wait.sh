# Wait for a started e2e maxd on a real clock deadline, and say why the wait
# ended. Sourced by e2e-maxd.sh and run-ui-tests.sh; POSIX sh.
#
# The wait used to count sleeps (100 x 0.2 s, 120 x 0.5 s), so on a loaded
# runner it gave up after 65 s of real time on a maxd that was still
# starting, and it said maxd had exited when it had not (task 475). Both
# waits are now deadline checks against the clock, and "exited" is printed
# only when the process is gone.

# maxd_output_tail <log-file>: print the last lines of a start's log, so the
# failure names what maxd said before it was killed. A log that was never
# written is named as missing, not as empty: a start that refused before maxd
# existed leaves no file at all (task 475 round 2, finding 4).
maxd_output_tail() {
  if [ ! -e "$1" ]; then
    echo "$1 was never written: maxd never started" >&2
  elif [ -s "$1" ]; then
    echo "last lines of $1:" >&2
    tail -n 20 "$1" >&2
  else
    echo "$1 is empty: maxd printed nothing before the wait ended" >&2
  fi
}

# maxd_wait <pid> <seconds> <check-command...>: return 0 as soon as the check
# command succeeds, 1 when the process is gone and 2 when the deadline
# passes. The message says which, and after how many seconds.
maxd_wait() {
  wait_pid=$1
  wait_seconds=$2
  shift 2
  wait_deadline=$(($(date +%s) + wait_seconds))
  while :; do
    if "$@"; then
      return 0
    fi
    if ! kill -0 "$wait_pid" 2>/dev/null; then
      echo "e2e maxd exited before it was ready" >&2
      return 1
    fi
    if [ "$(date +%s)" -ge "$wait_deadline" ]; then
      echo "the runner gave up waiting for maxd after $wait_seconds s" >&2
      return 2
    fi
    sleep 0.2
  done
}

# wait_for_maxd <pid> <seconds> <log-file> <check-command...>: the start
# script's wait, next to maxd. Return 0 when the check command succeeds; a
# wait that fails prints the tail of the log and returns 1.
wait_for_maxd() {
  inner_pid=$1
  inner_seconds=$2
  inner_log=$3
  shift 3
  maxd_wait "$inner_pid" "$inner_seconds" "$@" && return 0
  maxd_output_tail "$inner_log"
  return 1
}

# wait_for_start_script <pid> <seconds> <log-file> <check-command...>: the
# wait outside the start script. A start script that is gone printed the log
# of its own failure before it exited, so the same lines are not printed
# twice; only a deadline prints the tail here (task 475 round 2, finding 4).
# Two functions, not a switch in the environment: whether a variable set in
# front of a function call is still set after it, and passed on to the next
# start script, depends on the shell and on where the call stands.
wait_for_start_script() {
  outer_pid=$1
  outer_seconds=$2
  outer_log=$3
  shift 3
  maxd_wait "$outer_pid" "$outer_seconds" "$@" && return 0
  if [ $? -eq 2 ]; then
    maxd_output_tail "$outer_log"
  else
    echo "what the start script said is printed above" >&2
  fi
  return 1
}
