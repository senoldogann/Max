#!/bin/bash
# Stops a MaxMac build that is signed for a team but lost its entitlements.
#
# The keychain access group in mac/MaxMac.entitlements is what lets Max use
# the data-protection Keychain for the device proof key. Only an ad hoc build
# may drop it: the UI tests pass MAX_MAC_ENTITLEMENTS= without a team (see
# project.yml). A team build without it would still build and ship, and fail
# only at run time, when an approval needs the device proof.
set -euo pipefail

if [[ -n "${DEVELOPMENT_TEAM:-}" && -z "${CODE_SIGN_ENTITLEMENTS:-}" ]]; then
    echo "error: MaxMac is signed for team $DEVELOPMENT_TEAM without entitlements." \
        "Do not pass MAX_MAC_ENTITLEMENTS= together with MAX_DEVELOPMENT_TEAM." >&2
    exit 1
fi
