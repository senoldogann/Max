#!/bin/bash
# Print the build id of a bundled engine tree: SHA-256 over every file's path and content
# hash, in byte order of the paths. bundle_engine.sh copies only the engine source,
# pyproject.toml, uv.lock and .python-version; .venv, caches and __pycache__ are skipped
# anyway, and so is the build-id file itself, so the id can be written into the tree.
set -euo pipefail

engine="${1:?Usage: apps/scripts/engine_build_id.sh /path/to/engine}"
cd "$engine"
/usr/bin/find . -type f \
    ! -path ./src/maxd/build-id ! -path './.venv/*' ! -path '*/__pycache__/*' ! -path '*/.*_cache/*' \
    -print0 \
    | LC_ALL=C /usr/bin/sort -z \
    | /usr/bin/xargs -0 /usr/bin/shasum -a 256 \
    | /usr/bin/shasum -a 256 \
    | /usr/bin/awk '{ print $1 }'
