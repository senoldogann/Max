#!/usr/bin/env bash
# Tests changed.sh and verified_base.sh in a throwaway git repository, with a stub gh.
# The push-to-main path cannot run on a pull request, so its decisions are proven here.
# Usage: .github/scripts/test_changed.sh
set -euo pipefail

scripts="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
failures=0

repo="$work/repo"
git init -q -b main "$repo"
cd "$repo"
git config user.name test
git config user.email test@example.invalid
git config commit.gpgsign false

commit() { # commit <path> <message>: change one file and print the new sha
  mkdir -p "$(dirname "$1")"
  echo "$2" >> "$1"
  git add -A
  git commit -q -m "$2"
  git rev-parse HEAD
}

# changed <base> <prefix>...: print true or false as changed.sh reports it for HEAD.
changed() {
  local out="$work/output"
  : > "$out"
  GITHUB_OUTPUT="$out" "$scripts/changed.sh" "$1" code "${@:2}" > /dev/null
  sed -n 's/^code=//p' "$out"
}

expect() { # expect <name> <wanted> <got>
  if [[ "$2" == "$3" ]]; then
    echo "ok   $1"
  else
    echo "FAIL $1: wanted '$2', got '$3'"
    failures=$((failures + 1))
  fi
}

verified="$(commit engine/app.py verified)"
unverified="$(commit engine/app.py "code whose run failed or was cancelled")"
commit docs/notes.md "docs only" > /dev/null

# Gap 2: the old base (github.event.before) hides the unverified code push.
expect "old event.before base skips the docs push" false "$(changed "$unverified" engine/)"
expect "docs push after an unverified code push is changed" true "$(changed "$verified" engine/)"

# Same history, but this time the code push's run passed.
git checkout -q -b verified-branch "$unverified"
commit docs/notes.md "docs after a verified push" > /dev/null
expect "docs push after a verified push is unchanged" false "$(changed "$unverified" engine/)"

# Gap 1: three quick pushes; the second run is replaced while pending. The third run
# diffs against the last success (before the first push), so the second is covered.
git checkout -q main
commit apps/a.swift "push 1" > /dev/null
commit engine/app.py "push 2, run replaced while pending" > /dev/null
commit docs/notes.md "push 3, docs only" > /dev/null
expect "third push covers the dropped second push" true "$(changed "$verified" engine/)"
expect "event.before of the third push misses it" false "$(changed "$(git rev-parse HEAD~1)" engine/)"

expect "empty base is changed" true "$(changed "" engine/)"
expect "all-zero base is changed" true "$(changed 0000000000000000000000000000000000000000 engine/)"
expect "unknown base is changed" true "$(changed 1234567890abcdef1234567890abcdef12345678 engine/)"

base="$(git rev-parse HEAD)"
commit docs/engine/guide.md "engine/ inside another path" > /dev/null
commit engine-notes/x.md "a sibling that shares the name" > /dev/null
expect "prefix matches only at the start" false "$(changed "$base" engine/)"
commit api/openapiXjson "a dot is not a wildcard" > /dev/null
expect "a dot in a prefix is literal" false "$(changed "$base" api/openapi.json)"
expect "an exact file path matches" true "$(changed "$base" api/openapiXjson)"
git mv engine/app.py moved.py
git commit -q -m "rename out of engine/"
expect "a rename out of a prefix counts as a change there" true "$(changed "$(git rev-parse HEAD~1)" engine/)"

# Paths are read NUL-separated: a space or a newline in a name is part of one path.
base="$(git rev-parse HEAD)"
commit "engine/with space.py" "a file name with a space" > /dev/null
expect "a file name with a space is matched" true "$(changed "$base" engine/)"
base="$(git rev-parse HEAD)"
commit $'docs/first\nengine/second.md' "a file name with a newline" > /dev/null
expect "a newline in a name is read as one path" true "$(changed "$base" docs/)"
expect "a newline in a name does not start a new path" false "$(changed "$base" engine/)"

base="$(git rev-parse HEAD)"
git rm -q "engine/with space.py"
git commit -q -m "delete a file under engine/"
expect "a deleted file counts as a change" true "$(changed "$base" engine/)"
expect "an empty diff is unchanged" false "$(changed "$(git rev-parse HEAD)" engine/)"

# A prefix is a literal string, never a pattern.
base="$(git rev-parse HEAD)"
commit engine-notes/y.md "glob characters in a prefix" > /dev/null
expect "a star in a prefix is literal" false "$(changed "$base" 'engine*')"
expect "a question mark in a prefix is literal" false "$(changed "$base" 'engine?notes/')"
expect "a bracket in a prefix is literal" false "$(changed "$base" 'engine[-]notes/')"

# verified_base.sh with a stub gh on PATH.
stub="$work/bin"
mkdir -p "$stub"
cat > "$stub/gh" <<'GH'
#!/usr/bin/env bash
echo "$*" > "$STUB_ARGS"
[[ "$STUB_MODE" == fail ]] && exit 1
[[ "$STUB_MODE" == none ]] && exit 0
echo "$STUB_SHA"
GH
chmod +x "$stub/gh"
lookup() { # lookup <event> <stub mode>
  PATH="$stub:$PATH" GITHUB_EVENT_NAME="$1" STUB_MODE="$2" STUB_SHA="$verified" \
    STUB_ARGS="$work/args" PR_BASE_SHA=pr-base GITHUB_REPOSITORY=o/r \
    "$scripts/verified_base.sh" apps.yml 2> /dev/null
}
expect "pull request uses the PR base" pr-base "$(lookup pull_request ok)"
expect "push uses the last successful run" "$verified" "$(lookup push ok)"
expect "lookup asks for successful main push runs of this workflow" \
  "api repos/o/r/actions/workflows/apps.yml/runs?branch=main&event=push&status=success&exclude_pull_requests=true&per_page=1 --jq .workflow_runs[0].head_sha // empty" \
  "$(cat "$work/args")"
expect "a successful head newer than this run is not a base" "" "$(
  current="$(git rev-parse HEAD)"
  git checkout --quiet --detach "$verified"
  verified="$current" lookup push ok
  git checkout --quiet -
)"
expect "no successful run gives no base" "" "$(lookup push none)"
expect "a failed lookup gives no base" "" "$(lookup push fail)"
expect "no base from a failed lookup counts as changed" true "$(changed "$(lookup push fail)" engine/)"

if ((failures)); then
  echo "$failures failed"
  exit 1
fi
echo "all passed"
