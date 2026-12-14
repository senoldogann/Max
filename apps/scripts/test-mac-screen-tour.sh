#!/bin/sh
# Checks mac-screen-tour-export.py: a manifest's attachments become one PNG per
# page, named `<suggested name>.png`; a name without its exported file is
# counted and skipped; a repeated name fails instead of overwriting a page; and
# an empty manifest fails, so a tour that kept nothing cannot pass as green.
# Runs no UI test, no xcodebuild and no maxd.
# Usage: apps/scripts/test-mac-screen-tour.sh
set -eu

scripts_dir=$(cd "$(dirname "$0")" && pwd)
exporter="$scripts_dir/mac-screen-tour-export.py"

work=$(mktemp -d "${TMPDIR:-/tmp}/mac-screen-tour-check.XXXXXX")
trap 'rm -rf "$work"' EXIT
failures=0

check_text() {
  if printf '%s' "$2" | grep -F -q -e "$3"; then
    echo "ok   $1"
  else
    echo "FAIL $1: output was: $2"
    failures=$((failures + 1))
  fi
}

check_file() {
  if [ -f "$2" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: $2 is missing"
    failures=$((failures + 1))
  fi
}

check_status() {
  if [ "$2" -eq "$3" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: status $2, expected $3"
    failures=$((failures + 1))
  fi
}

# A result bundle's export: a manifest plus the files it names.
exported="$work/exported"
mkdir -p "$exported"
printf 'png-bytes\n' >"$exported/AAA-1_0_1A1A.png"
printf 'png-bytes\n' >"$exported/BBB-1_0_1B1B.png"
cat >"$exported/manifest.json" <<'JSON'
{
  "tests": [
    {
      "testIdentifier": "MaxMacTourUITests/testChatPagesInBothAppearances()",
      "attachments": [
        {
          "exportedFileName": "AAA-1_0_1A1A.png",
          "suggestedHumanReadableName": "onboarding-light-en"
        },
        {
          "exportedFileName": "BBB-1_0_1B1B.png",
          "suggestedHumanReadableName": "chat-history-light-en.png"
        },
        {
          "exportedFileName": "CCC-1_0_1C1C.png",
          "suggestedHumanReadableName": "goals-light-en"
        }
      ]
    }
  ]
}
JSON

tour="$work/tour"
out=$(python3 "$exporter" "$exported/manifest.json" "$exported" "$tour")
check_status "a manifest with two exported pages passes" "$?" 0
check_file "the first page keeps its suggested name" "$tour/onboarding-light-en.png"
check_file "a name that already ends in .png is not doubled" "$tour/chat-history-light-en.png"
check_text "the page whose file is missing is counted, not kept" "$out" "1 attachment(s) had no exported file"
check_status "a name without its file does not fail the run" "$?" 0

# The same page twice would overwrite the reader's evidence.
duplicate="$work/duplicate"
cat >"$work/duplicate-manifest.json" <<'JSON'
{
  "tests": [
    {
      "attachments": [
        { "exportedFileName": "AAA-1_0_1A1A.png", "suggestedHumanReadableName": "chat-light-en" },
        { "exportedFileName": "BBB-1_0_1B1B.png", "suggestedHumanReadableName": "chat-light-en" }
      ]
    }
  ]
}
JSON
set +e
python3 "$exporter" "$work/duplicate-manifest.json" "$exported" "$duplicate" \
  >"$work/duplicate.out" 2>&1
duplicate_status=$?
set -e
check_status "a repeated page name fails" "$duplicate_status" 1
check_text "the repeated name is named" "$(cat "$work/duplicate.out")" "duplicate screenshot name: chat-light-en"

# A run that kept nothing is a failed export, never a green tour.
printf '{"tests": []}\n' >"$work/empty-manifest.json"
set +e
python3 "$exporter" "$work/empty-manifest.json" "$exported" "$work/empty" \
  >"$work/empty.out" 2>&1
empty_status=$?
set -e
check_status "an empty manifest fails" "$empty_status" 1
check_text "the empty export says it kept nothing" "$(cat "$work/empty.out")" "kept 0 screenshot(s)"

set +e
python3 "$exporter" "$exported/manifest.json" >"$work/usage.out" 2>&1
usage_status=$?
set -e
check_status "the wrong number of arguments is refused" "$usage_status" 2
check_text "the refusal prints the usage" \
  "$(cat "$work/usage.out")" "Usage: mac-screen-tour-export.py <manifest.json> <exported folder> <tour folder>"

if [ "$failures" -ne 0 ]; then
  echo "=== $failures check(s) failed"
  exit 1
fi
echo "=== every check passed"
