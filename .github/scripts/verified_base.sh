#!/usr/bin/env bash
# Usage: verified_base.sh <workflow file name, e.g. apps.yml>
# Prints the commit changed.sh diffs against, or nothing (then everything counts as changed).
#
# Pull request: the PR's base commit (PR_BASE_SHA).
# Push to main: the head commit of the last successful push run of this workflow on main,
# not github.event.before. A cancelled, replaced or failed run is never a base, so its
# changes stay in the diff of every later run until one passes. A green run that skipped
# jobs is a valid base: it was green against an earlier verified base, so by induction
# every job's inputs at its head match a commit where that job really ran and passed.
# The one assumption: a job's result depends only on the files under its path prefixes.
#
# Needs GH_TOKEN with actions: read, GITHUB_REPOSITORY and GITHUB_EVENT_NAME.
# A failed lookup prints nothing and warns; it never fails the step into a skip.
set -euo pipefail

workflow="$1"

if [[ "${GITHUB_EVENT_NAME:-}" == pull_request ]]; then
  echo "${PR_BASE_SHA:-}"
  exit 0
fi

if ! sha="$(gh api \
  "repos/${GITHUB_REPOSITORY:?}/actions/workflows/$workflow/runs?branch=main&event=push&status=success&exclude_pull_requests=true&per_page=1" \
  --jq '.workflow_runs[0].head_sha // empty')"; then
  echo "::warning::Could not read the last successful $workflow run on main; testing everything." >&2
  exit 0
fi
if [[ -z "$sha" ]]; then
  echo "No successful $workflow run on main yet; testing everything." >&2
  exit 0
fi
# An older rerun or rewritten main can see a newer or unrelated successful head.
# Only an ancestor is a valid checkpoint for the commit being tested.
if ! git merge-base --is-ancestor "$sha" HEAD 2>/dev/null; then
  echo "::warning::Last successful $workflow head is not an ancestor; testing everything." >&2
  exit 0
fi
echo "Last successful $workflow run on main tested $sha." >&2
echo "$sha"
