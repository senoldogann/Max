#!/bin/sh
# After merging main into a branch: regenerate the committed generated files from the merged
# tree and stage them. The `generated` merge driver keeps our side of these during the merge,
# so this is the step that makes them match the merged code. Run from anywhere in the repo;
# commit the result if it staged anything. Stops before regenerating while conflict markers
# remain in the tree.
set -eu
cd "$(git rev-parse --show-toplevel)"
if ! git diff --check; then
    echo "finish_merge.sh: git diff --check reported conflict markers or whitespace errors; resolve them before regenerating" >&2
    exit 1
fi
if git grep -n -E '^(<<<<<<<|>>>>>>>) '; then
    echo "finish_merge.sh: conflict markers remain; resolve them before regenerating" >&2
    exit 1
fi
cd engine
uv run python scripts/generate_openapi.py
uv run python scripts/generate_prompt_surface.py
uv run python scripts/generate_schema_fixture.py
uv run python scripts/generate_live_schema.py
git add openapi.json live-schema.json tests/evals/prompt_surface tests/fixtures/schema.sql
git diff --cached --stat -- openapi.json live-schema.json tests/evals/prompt_surface tests/fixtures/schema.sql
