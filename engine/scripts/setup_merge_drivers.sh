#!/bin/sh
# Register the repository's merge drivers in this clone's git config (run once per clone;
# worktrees share it). `.gitattributes` names the drivers; git only runs drivers a clone defines.
#   xcstrings: string catalogs merge as JSON, key by key (engine/scripts/merge_xcstrings.py).
#   generated: openapi.json, the prompt-surface snapshot and the schema fixture keep our side;
#              they are regenerated after the merge by engine/scripts/finish_merge.sh, never
#              merged by hand.
set -eu
git config merge.xcstrings.name "Xcode string catalog, merged key by key"
git config merge.xcstrings.driver 'python3 -I "$(git rev-parse --show-toplevel)/engine/scripts/merge_xcstrings.py" %O %A %B'
git config merge.generated.name "generated file, regenerated after the merge"
git config merge.generated.driver true
echo "merge drivers registered: xcstrings, generated"
