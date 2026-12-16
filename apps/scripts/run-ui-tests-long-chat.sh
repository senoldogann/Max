# The long-chat phases (task 881), sourced by run-ui-tests.sh: a fresh
# long-chat-fixture maxd per platform, because the test seeds 54 turns over
# the API and sends one more from the composer, consuming every turn.

mac_long_chat() {
  TEST_RUNNER_MAX_E2E_LONG_CHAT=1
  export TEST_RUNNER_MAX_E2E_LONG_CHAT
  ui_test MaxMac 'platform=macOS' \
    -only-testing:MaxMacUITests/MaxMacLongChatUITests
  unset TEST_RUNNER_MAX_E2E_LONG_CHAT
}

ios_long_chat() {
  TEST_RUNNER_MAX_E2E_LONG_CHAT=1
  export TEST_RUNNER_MAX_E2E_LONG_CHAT
  ui_test MaxIOS "$ios_destination" \
    -only-testing:MaxIOSUITests/MaxIOSLongChatUITests
  unset TEST_RUNNER_MAX_E2E_LONG_CHAT
}
