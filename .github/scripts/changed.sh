#!/usr/bin/env bash
# Usage: changed.sh <base sha> <output name> <path prefix>...
# Writes "<output name>=true" to $GITHUB_OUTPUT when any file changed since <base sha>
# starts with one of the prefixes, "false" otherwise. A missing or all-zero base (a new
# branch) counts as changed, so nothing is skipped by accident.
set -euo pipefail

base="$1"
name="$2"
shift 2

if [[ -z "$base" || "$base" =~ ^0+$ ]] || ! git cat-file -e "$base^{commit}" 2>/dev/null; then
  echo "No usable base commit ($base); treating $name as changed."
  echo "$name=true" >> "$GITHUB_OUTPUT"
  exit 0
fi

changed="$(git diff --name-only "$base" HEAD)"
for prefix in "$@"; do
  if grep -q -- "^${prefix}" <<< "$changed"; then
    echo "$name: changed under $prefix"
    echo "$name=true" >> "$GITHUB_OUTPUT"
    exit 0
  fi
done
echo "$name: nothing changed under $*"
echo "$name=false" >> "$GITHUB_OUTPUT"
