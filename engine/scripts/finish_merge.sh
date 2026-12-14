#!/bin/sh
# After merging main into a branch: regenerate the committed generated files from the merged
# tree and stage them. The `generated` merge driver keeps our side of these during the merge,
# so this is the step that makes them match the merged code. Run from anywhere in the repo;
# commit the result if it staged anything.
set -eu
cd "$(git rev-parse --show-toplevel)/engine"
uv run python scripts/generate_openapi.py
uv run python scripts/generate_prompt_surface.py
git add openapi.json tests/evals/prompt_surface
git diff --cached --stat -- openapi.json tests/evals/prompt_surface
