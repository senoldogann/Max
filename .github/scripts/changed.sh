#!/usr/bin/env bash
# Usage: changed.sh <base sha> <output name> <path prefix>...
# Writes "<output name>=true" to $GITHUB_OUTPUT when any file that differs between
# <base sha> and HEAD starts with one of the prefixes, "false" otherwise. Prefixes are
# literal strings matched at the start of the path. A missing, all-zero or unknown base
# counts as changed, so nothing is skipped by accident. No network access: the base
# comes from verified_base.sh.
set -euo pipefail

base="$1"
name="$2"
shift 2

if [[ -z "$base" || "$base" =~ ^0+$ ]] || ! git cat-file -e "$base^{commit}" 2>/dev/null; then
  echo "No usable base commit ($base); treating $name as changed."
  echo "$name=true" >> "$GITHUB_OUTPUT"
  exit 0
fi

list="$(mktemp)"
trap 'rm -f "$list"' EXIT
git diff -z --no-renames --name-only "$base" HEAD > "$list"
while IFS= read -r -d '' path; do
  for prefix in "$@"; do
    if [[ "$path" == "$prefix"* ]]; then
      echo "$name: $path changed under $prefix (base $base)"
      echo "$name=true" >> "$GITHUB_OUTPUT"
      exit 0
    fi
  done
done < "$list"
echo "$name: nothing changed under $* since $base"
echo "$name=false" >> "$GITHUB_OUTPUT"
