# Validate the numeric settings of a UI test run before any phase reads them.
# Sourced by run-ui-tests.sh before it creates, starts or contacts anything,
# and by test-ui-test-launch-retry.sh; POSIX sh.
#
# A bad value stops the run with status 2 and a message that names the
# setting, instead of a shell error inside a phase. `abc` makes an attempt
# count compare as a number and retry for ever, `1.5` is a fatal arithmetic
# error under `set -e`, and the shell reads 08 as octal and stops, so a
# leading zero is refused too. Six digits at most: a longer value overflows
# the shell's arithmetic, such as the size bound's conversion to kilobytes.

# validate_whole_number <name> <value>: refuse anything but a whole number of
# at most six digits with no leading zero. 0 itself is allowed.
validate_whole_number() {
  case "$2" in
    '' | *[!0-9]* | 0?* | ???????*)
      echo "$1 must be a whole number of at most 6 digits with no leading zero, not '$2'" >&2
      exit 2
      ;;
  esac
}

# validate_count <name> <value>: a whole number, as above, that is at least 1.
validate_count() {
  validate_whole_number "$1" "$2"
  if [ "$2" -lt 1 ]; then
    echo "$1 must be at least 1, not '$2'" >&2
    exit 2
  fi
}

# validate_ui_test_settings: the four settings, each with the default the run
# uses when it is unset or empty.
validate_ui_test_settings() {
  validate_count MAX_E2E_START_SECONDS "${MAX_E2E_START_SECONDS:-90}"
  validate_count UI_TEST_LAUNCH_ATTEMPTS "${UI_TEST_LAUNCH_ATTEMPTS:-3}"
  validate_whole_number UI_TEST_LAUNCH_WAIT_SECONDS "${UI_TEST_LAUNCH_WAIT_SECONDS:-15}"
  validate_whole_number ARTIFACT_MAX_MB "${ARTIFACT_MAX_MB:-300}"
}
