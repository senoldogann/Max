#!/bin/bash
# Stops a MaxMac build that is signed for a team but lost its keychain
# access group.
#
# The keychain access group in mac/MaxMac.entitlements is what lets Max use
# the data-protection Keychain for the device proof key. Only an ad hoc build
# may drop it: the UI tests pass MAX_MAC_ENTITLEMENTS= without a team (see
# project.yml). A team build without it would still build and ship, and fail
# only at run time, when an approval needs the device proof.
#
# A build that is not signed at all (CODE_SIGNING_ALLOWED=NO) passes: it
# claims no entitlement, so it has none to lose.
# apps/scripts/test-check-mac-entitlements.sh checks every case.
set -euo pipefail

if [[ -z "${DEVELOPMENT_TEAM:-}" || "${CODE_SIGNING_ALLOWED:-}" == NO ]]; then
    exit 0
fi

if [[ -z "${CODE_SIGN_ENTITLEMENTS:-}" ]]; then
    echo "error: MaxMac is signed for team $DEVELOPMENT_TEAM without entitlements." \
        "Do not pass MAX_MAC_ENTITLEMENTS= together with MAX_DEVELOPMENT_TEAM." >&2
    exit 1
fi

case "$CODE_SIGN_ENTITLEMENTS" in
    /*) entitlements=$CODE_SIGN_ENTITLEMENTS ;;
    *) entitlements="${SRCROOT:?run this as the MaxMac build phase}/$CODE_SIGN_ENTITLEMENTS" ;;
esac

# The file is only read: PlistBuddy writes nothing without a Save command.
if ! /usr/libexec/PlistBuddy -c 'Print :keychain-access-groups:0' "$entitlements" >/dev/null 2>&1; then
    echo "error: MaxMac is signed for team $DEVELOPMENT_TEAM, but $entitlements" \
        "has no keychain access group. Sign a team build with mac/MaxMac.entitlements." >&2
    exit 1
fi
