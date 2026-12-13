#!/bin/sh
# Checks check_mac_entitlements.sh: a build signed for a team must carry the
# keychain access group, and a build without a team, or one that is not
# signed at all, must pass. Builds nothing and signs nothing.
# Usage: apps/scripts/test-check-mac-entitlements.sh
set -eu

scripts=$(cd "$(dirname "$0")" && pwd)
apps=$(dirname "$scripts")

work=$(mktemp -d "${TMPDIR:-/tmp}/entitlements-check.XXXXXX")
trap 'rm -rf "$work"' EXIT
failures=0

# plist <file> <body of the top-level dict>
plist() {
  printf '%s\n' \
    '<?xml version="1.0" encoding="UTF-8"?>' \
    '<plist version="1.0"><dict>' "$2" '</dict></plist>' >"$1"
}

plist "$work/no-group.entitlements" \
  '<key>com.apple.security.app-sandbox</key><false/>'
plist "$work/empty-group.entitlements" \
  '<key>keychain-access-groups</key><array/>'

# check <description> <expected: pass|fail> [SETTING=value...]: runs the
# guard with only those build settings, as the Xcode build phase would.
check() {
  description=$1
  expected=$2
  shift 2
  if env -i SRCROOT="$apps" "$@" /bin/bash "$scripts/check_mac_entitlements.sh" >/dev/null 2>&1; then
    got=pass
  else
    got=fail
  fi
  if [ "$got" = "$expected" ]; then
    echo "ok   $description"
  else
    echo "FAIL $description: the guard said $got, expected $expected"
    failures=$((failures + 1))
  fi
}

team=DEVELOPMENT_TEAM=ABCDE12345
shipped=mac/MaxMac.entitlements

check "no team, the shipped entitlements" pass \
  "CODE_SIGN_ENTITLEMENTS=$shipped"
check "no team, no entitlements (the UI test build)" pass \
  CODE_SIGN_ENTITLEMENTS=
check "a team, the shipped entitlements" pass \
  "$team" "CODE_SIGN_ENTITLEMENTS=$shipped"
check "a team, the shipped entitlements by absolute path" pass \
  "$team" "CODE_SIGN_ENTITLEMENTS=$apps/$shipped"
check "a team, empty entitlements" fail \
  "$team" CODE_SIGN_ENTITLEMENTS=
check "a team, entitlements not set" fail \
  "$team"
check "a team, a file without the access group" fail \
  "$team" "CODE_SIGN_ENTITLEMENTS=$work/no-group.entitlements"
check "a team, a file with an empty access group list" fail \
  "$team" "CODE_SIGN_ENTITLEMENTS=$work/empty-group.entitlements"
check "a team, an empty file" fail \
  "$team" CODE_SIGN_ENTITLEMENTS=/dev/null
check "a team, a file that does not exist" fail \
  "$team" "CODE_SIGN_ENTITLEMENTS=$work/missing.entitlements"
check "a team, but the build is not signed" pass \
  "$team" CODE_SIGN_ENTITLEMENTS= CODE_SIGNING_ALLOWED=NO
check "a team, signing allowed, empty entitlements" fail \
  "$team" CODE_SIGN_ENTITLEMENTS= CODE_SIGNING_ALLOWED=YES

if [ "$failures" -ne 0 ]; then
  echo "$failures check(s) failed"
  exit 1
fi
echo "all checks passed"
