# Task 600's opt-in baseline, sourced by the regular UI test runner.
# Test-only checkout, scripted provider, fresh throwaway databases.
# No user profiles, screenshots, result bundles, or tokens are archived here:
# only the JSON created by ReplyTimingMetrics, even when the test succeeds.

reply_timing_cases() {
  if [ "${MAX_REPLY_TIMING_REDUCE_MOTION_CONTROL:-0}" = 1 ]; then
    printf '%s\n' long
  elif [ -n "${MAX_REPLY_TIMING_CASE:-}" ]; then
    printf '%s\n' "$MAX_REPLY_TIMING_CASE"
  else
    printf '%s\n' 'short approval browser long'
  fi
}

reply_timing_phase() {
  timing_platform=$1
  timing_case=$2
  timing_control=${MAX_REPLY_TIMING_REDUCE_MOTION_CONTROL:-0}
  data_dir=$(mktemp -d "${TMPDIR:-/tmp}/max-ui.XXXXXX")
  ready_file="$data_dir.ready"
  phase_fixture="$data_dir/reply-timing.json"
  TEST_RUNNER_MAX_DATA_DIR=$data_dir
  TEST_RUNNER_MAX_REPLY_TIMING_COMMIT=$(git -C "$apps_dir" rev-parse HEAD)
  MAX_APPROVAL_TIMEOUT_SECONDS=120
  export TEST_RUNNER_MAX_DATA_DIR TEST_RUNNER_MAX_REPLY_TIMING_COMMIT MAX_APPROVAL_TIMEOUT_SECONDS

  timing_count=6
  set --
  if [ "$timing_control" = 1 ]; then
    timing_count=1
    set -- --reduce-motion-control
  fi
  TEST_RUNNER_MAX_REPLY_TIMING_MANIFEST=$(
    cd "$apps_dir/../engine" &&
      uv run --no-sync python "$apps_dir/uitests/reply-timing-fixture.py" "$data_dir" "$timing_case" "$@"
  )
  case "$timing_platform" in
    mac) timing_scheme=MaxMac; timing_destination='platform=macOS' ;;
    ios) timing_scheme=MaxIOS; timing_destination=$ios_destination ;;
    *) echo "unknown reply timing platform: $timing_platform" >&2; return 2 ;;
  esac
  TEST_RUNNER_MAX_REPLY_TIMING_DESTINATION=$timing_destination
  export TEST_RUNNER_MAX_REPLY_TIMING_MANIFEST TEST_RUNNER_MAX_REPLY_TIMING_DESTINATION
  start_maxd_on "$phase_fixture"

  timing_status=0
  ui_test "$timing_scheme" "$timing_destination" -parallel-testing-enabled NO \
    "-only-testing:${timing_scheme}UITests/${timing_scheme}ReplyTimingUITests/testReplyTimingBaseline" ||
      timing_status=$?
  # Only the attempt that actually ran the test can have measurement
  # attachments. Keep completed samples on failure too, but do not hide it.
  timing_bundle=""
  for timing_attempt in "$phase_artifacts"/run.*/status; do
    [ -f "$timing_attempt" ] || continue
    if [ "$(cat "$timing_attempt")" -eq 0 ] || ! launch_refused "$(dirname "$timing_attempt")/xcodebuild.log"; then
      timing_bundle="$(dirname "$timing_attempt")/result.xcresult"
      break
    fi
  done
  if [ -d "$timing_bundle" ]; then
    timing_export="$data_dir/reply-timing-export"
    mkdir -p "$timing_export"
    xcrun xcresulttool export attachments --path "$timing_bundle" --output-path "$timing_export" ||
      return 1
    timing_motion=normal
    [ "$timing_control" -ne 1 ] || timing_motion=reduce-motion
    timing_output="${MAX_REPLY_TIMING_OUTPUT_DIR:-$(artifacts_root_dir)/reply-timing-measurements}"
    timing_output="$timing_output/$timing_platform/$timing_case/$timing_motion"
    /usr/bin/python3 "$apps_dir/uitests/reply-timing-export.py" \
      "$timing_export" "$timing_output" "$timing_count" || return 1
  else
    echo "reply timing did not produce an xcresult bundle" >&2
    [ "$timing_status" -ne 0 ] || return 1
  fi
  stop_maxd
  return "$timing_status"
}

run_reply_timing_phases() {
  timing_platform=$1
  case "$timing_platform" in
    mac)
      run_recorded_phase "$phase_results" "" mac-build build_mac
      blocker=$(failed_step "$phase_results" mac-build)
      planned_phases=$((planned_phases + 1))
      ;;
    ios)
      run_recorded_phase "$phase_results" "" ios-build build_ios
      if wait "$boot_pid"; then
        record_phase "$phase_results" ios-simulator-boot passed ""
      else
        cat "$boot_log" >&2
        record_phase "$phase_results" ios-simulator-boot failed "see the boot log above"
      fi
      boot_pid=""
      blocker=$(failed_step "$phase_results" ios-build)
      [ -n "$blocker" ] || blocker=$(failed_step "$phase_results" ios-simulator-boot)
      planned_phases=$((planned_phases + 2))
      ;;
    *) return 2 ;;
  esac
  for timing_case in $(reply_timing_cases); do
    case "$timing_case" in short|approval|browser|long) ;; *) return 2 ;; esac
    run_recorded_phase "$phase_results" "$blocker" "$timing_platform-reply-timing-$timing_case" \
      reply_timing_phase "$timing_platform" "$timing_case"
    planned_phases=$((planned_phases + 1))
  done
}
