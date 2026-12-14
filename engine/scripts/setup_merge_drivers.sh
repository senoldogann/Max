#!/bin/sh
# Register the repository's merge drivers for this clone (run once per clone, and again after
# merge_xcstrings.py changes; worktrees share the result).
#   xcstrings: string catalogs merge as JSON, key by key (engine/scripts/merge_xcstrings.py).
#   generated: openapi.json, the prompt-surface snapshot and the schema fixture keep our side;
#              they are regenerated after the merge by engine/scripts/finish_merge.sh, never
#              merged by hand.
# The driver is copied into the clone's git directory and the rules into its info/attributes,
# so they also apply when merging main into a branch that does not have them yet: git reads
# `.gitattributes` and the driver script from the branch being merged into, not from main.
set -eu
TOP=$(git rev-parse --show-toplevel)
COMMON=$(cd "$(git rev-parse --git-common-dir)" && pwd)
mkdir -p "$COMMON/merge-drivers" "$COMMON/info"
cp "$TOP/engine/scripts/merge_xcstrings.py" "$COMMON/merge-drivers/merge_xcstrings.py"
git config merge.xcstrings.name "Xcode string catalog, merged key by key"
git config merge.xcstrings.driver "python3 -I \"$COMMON/merge-drivers/merge_xcstrings.py\" %O %A %B"
git config merge.generated.name "generated file, regenerated after the merge"
git config merge.generated.driver true
ATTRIBUTES="$COMMON/info/attributes"
touch "$ATTRIBUTES"
grep -v '^#' "$TOP/.gitattributes" | while IFS= read -r rule; do
  [ -z "$rule" ] && continue
  grep -qxF "$rule" "$ATTRIBUTES" || printf '%s\n' "$rule" >> "$ATTRIBUTES"
done
echo "merge drivers registered: xcstrings, generated"
