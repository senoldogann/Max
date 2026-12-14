#!/bin/sh
# Checks check-mac-parity.py: the matrix in docs/mac-parity.md passes, and each
# way it can drift fails with the reason: a missing row, a row twice, a Mac file
# that does not exist, a counterpart that is neither MISSING nor a file, an
# empty gap, and a wrong header. Runs no app and no Mac.
# Usage: apps/scripts/test-check-mac-parity.sh
set -eu

scripts_dir=$(cd "$(dirname "$0")" && pwd)
repo_dir=$(cd "$scripts_dir/../.." && pwd)
checker="$scripts_dir/check-mac-parity.py"

work=$(mktemp -d "${TMPDIR:-/tmp}/mac-parity-check.XXXXXX")
trap 'rm -rf "$work"' EXIT
failures=0

check_status() {
  if [ "$2" -eq "$3" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1: status $2, expected $3"
    failures=$((failures + 1))
  fi
}

check_text() {
  if printf '%s' "$2" | grep -F -q -e "$3"; then
    echo "ok   $1"
  else
    echo "FAIL $1: output was: $2"
    failures=$((failures + 1))
  fi
}

# The real matrix passes on the real tree.
set +e
out=$(python3 "$checker" "$repo_dir/docs/mac-parity.md" "$repo_dir" 2>&1)
set -e
check_status "the committed matrix passes" "$?" 0
check_text "the pass names the row count" "$out" "18 rows checked"

# A fixture matrix with one row per required feature, all rows valid.
matrix="$work/matrix.md"
python3 - "$matrix" "$work" <<'PY'
import sys

features = [
    "Chat screen", "Composer and attachments", "Approval card", "Live card",
    "Profile segments", "Soul and Memory", "Feed", "Ideas", "Goals",
    "Schedules", "Settings pages", "Pairing", "Notifications and answers",
    "Drawer", "Search", "Activity", "Voice", "Library",
]
target, work = sys.argv[1], sys.argv[2]
lines = [
    "# A fixture",
    "",
    "## Matrix",
    "",
    "| iPhone feature | Mac counterpart | design.md macOS | Gap |",
    "| --- | --- | --- | --- |",
]
for feature in features:
    lines.append(f"| {feature} | `apps/mac/MacInspector.swift` | Same panel | One gap |")
open(target, "w").write("\n".join(lines) + "\n")
PY

run_check() {
  python3 "$checker" "$1" "$repo_dir" 2>&1
}

set +e
out=$(run_check "$matrix")
status=$?
set -e
check_status "a complete fixture passes" "$status" 0

# One row missing.
grep -v '^| Library |' "$matrix" >"$work/missing.md"
set +e
out=$(run_check "$work/missing.md")
status=$?
set -e
check_status "a missing row fails" "$status" 1
check_text "the missing row is named" "$out" "Library: no row"

# One row twice.
{ cat "$matrix"; printf '%s\n' '| Feed | `apps/mac/MacFeedScreen.swift` | Same tiles | One gap |'; } >"$work/twice.md"
set +e
out=$(run_check "$work/twice.md")
status=$?
set -e
check_status "a row twice fails" "$status" 1
check_text "the repeated row is named" "$out" "Feed: 2 rows, expected one"

# A Mac file that does not exist.
sed 's#`apps/mac/MacInspector.swift`#`apps/mac/Gone.swift`#' "$matrix" >"$work/gone.md"
set +e
out=$(run_check "$work/gone.md")
status=$?
set -e
check_status "a named file that is gone fails" "$status" 1
check_text "the gone file is named" "$out" "apps/mac/Gone.swift does not exist"

# A counterpart that is neither MISSING nor a file.
sed 's#| `apps/mac/MacInspector.swift` |#| yes |#' "$matrix" >"$work/nofile.md"
set +e
out=$(run_check "$work/nofile.md")
status=$?
set -e
check_status "a counterpart that is no file fails" "$status" 1
check_text "the row without a file is named" "$out" "is neither MISSING nor a file"

# An empty gap cell.
sed 's#| One gap |$#|  |#' "$matrix" >"$work/nogap.md"
set +e
out=$(run_check "$work/nogap.md")
status=$?
set -e
check_status "a row without a gap fails" "$status" 1
check_text "the row without a gap is named" "$out" "no gap line"

# A wrong header.
sed 's#| iPhone feature | Mac counterpart | design.md macOS | Gap |#| Feature | Mac | Design | TODO |#' \
  "$matrix" >"$work/header.md"
set +e
out=$(run_check "$work/header.md")
status=$?
set -e
check_status "a wrong header fails" "$status" 1
check_text "the expected header is printed" "$out" \
  "the Matrix table's header is not: iPhone feature | Mac counterpart | design.md macOS | Gap"

set +e
python3 "$checker" "$matrix" >"$work/usage.out" 2>&1
usage_status=$?
set -e
check_status "the wrong number of arguments is refused" "$usage_status" 2

if [ "$failures" -ne 0 ]; then
  echo "=== $failures check(s) failed"
  exit 1
fi
echo "=== every check passed"
