#!/bin/bash
# Smoke the bundled uv, the updater's build-id decision and the installed entry point without
# using the owner's daemon, data, launchd job or model. Everything lives under a scratch HOME.
set -euo pipefail

app="${1:?Usage: apps/scripts/install-smoke.sh /path/to/Max.app}"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
app="$(cd "$app" && pwd)"
uv="$app/Contents/Helpers/uv"
source="$app/Contents/Resources/engine"
scratch="$(mktemp -d)"
pid=
cleanup() {
    stop_daemon
    rm -rf "$scratch"
}
stop_daemon() {
    if [[ -n "$pid" ]]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
        pid=
    fi
}
trap cleanup EXIT
home="$scratch/test home"
root="$home/Library/Application Support/Max"
engine="$root/engine"
python="$engine/.venv/bin/python"
mkdir -p "$root" "$scratch/logs"

# Products and the smoke run exactly the same Swift command builder, layout and decision.
kit="$repo/apps/MaxKit/Sources/MaxKit/Agent"
swiftc "$kit/EngineInstallCommand.swift" "$kit/EngineInstallLayout.swift" "$kit/EngineBuild.swift" \
    "$kit/EngineSchemaGuard.swift" "$kit/EngineDatabaseSchema.swift" \
    "$repo/apps/scripts/EngineInstallSmoke.swift" -o "$scratch/install"
"$uv" --version

expect_install() {
    local output
    output="$("$scratch/install" "$uv" "$1" "$home" "$root")"
    [[ "$output" == "$2 $3" ]] || { echo "error: expected '$2 $3', got '$output'" >&2; exit 1; }
    [[ "$(cat "$engine/.max-version")" == "$3" ]] || { echo "error: receipt is not $3" >&2; exit 1; }
    echo "Updater decision: $output"
}

installed_build() {
    env -i HOME="$home" PATH="/usr/bin:/bin" "$python" -I -c \
        'from maxd.build import ENGINE_BUILD_FILE, read_engine_build; print(read_engine_build(ENGINE_BUILD_FILE))'
}

first="$(cat "$source/src/maxd/build-id")"
[[ "$first" == "$(/bin/bash "$repo/apps/scripts/engine_build_id.sh" "$source")" ]] \
    || { echo "error: the bundled build id does not match the bundled engine tree" >&2; exit 1; }
expect_install "$source" installed "$first"
"$python" --version
test -x "$engine/.venv/bin/maxd"

# Reserve distinct loopback ports for the fixture; production keeps 8770/8771.
read -r port tailnet < <("$python" - <<'PY'
import socket
with socket.socket() as primary, socket.socket() as secondary:
    primary.bind(("127.0.0.1", 0))
    secondary.bind(("127.0.0.1", 0))
    print(primary.getsockname()[1], secondary.getsockname()[1])
PY
)
env -i HOME="$home" PATH="/usr/bin:/bin:/usr/sbin:/sbin" MAX_DATA_DIR="$root" \
    MAX_LOG_DIR="$scratch/logs" MAX_PROVIDER=opencode-go MAX_TAILNET_PORT="$tailnet" \
    "$python" - "$port" "$engine/.venv/bin/maxd" >"$scratch/daemon.log" 2>&1 <<'PY' &
import os
import runpy
import sys
from dataclasses import replace
from unittest.mock import patch
from maxd.settings import Settings

settings = replace(Settings.load(os.environ), port=int(sys.argv[1]))
with patch.object(Settings, "load", return_value=settings):
    runpy.run_path(sys.argv[2], run_name="__main__")
PY
pid=$!
endpoint="http://127.0.0.1:$port"
verified=
for _ in $(seq 1 60); do
    if kill -0 "$pid" 2>/dev/null && [[ -s "$root/local-device-token" ]] \
        && health="$(curl --noproxy '*' -fsS --max-time 1 "$endpoint/v1/health" 2>/dev/null)"; then
        version="$(curl --noproxy '*' -fsS --max-time 1 \
            -H "Authorization: Bearer $(cat "$root/local-device-token")" "$endpoint/v1/version")"
        published="$(/usr/bin/awk -F '"' '/^version = "/ { print $2; exit }' "$engine/pyproject.toml")"
        "$python" - "$health" "$version" "$published" "$first" <<'PY'
import json
import sys
health, version = map(json.loads, sys.argv[1:3])
assert health == {"status": "ok"}, health
assert version["engine_version"] == sys.argv[3] and version["api_version"] >= 1, version
assert version["engine_build"] == sys.argv[4], version
print(
    f"Relocated maxd: health {health['status']}; version {version['engine_version']};"
    f" build {version['engine_build']}; API {version['api_version']}"
)
PY
        cmp "$root/SOUL.md" "$engine/src/maxd/defaults/SOUL.md"
        cmp "$root/MEMORY.md" "$engine/src/maxd/defaults/MEMORY.md"
        echo "Both packaged memory templates seeded; no live provider call."
        verified=1
        break
    fi
    sleep 0.25
done
if [[ -z "$verified" ]]; then
    cat "$scratch/daemon.log" >&2
    exit 1
fi
stop_daemon

# The same bundle again is a no-op: the engine directory is not replaced.
tree="$(stat -f %i "$engine")"
expect_install "$source" current "$first"
[[ "$(stat -f %i "$engine")" == "$tree" ]] || { echo "error: same bundle replaced the engine" >&2; exit 1; }

# A bundle whose engine source changed under the same marketing version replaces the engine.
changed="$scratch/changed engine"
cp -R "$source" "$changed"
printf '\n# install-smoke: changed engine source\n' >> "$changed/src/maxd/__init__.py"
second="$(/bin/bash "$repo/apps/scripts/engine_build_id.sh" "$changed")"
printf '%s\n' "$second" > "$changed/src/maxd/build-id"
[[ "$second" != "$first" ]] || { echo "error: a source change kept the build id" >&2; exit 1; }
expect_install "$changed" installed "$second"
[[ "$(stat -f %i "$engine")" != "$tree" ]] || { echo "error: changed bundle kept the engine" >&2; exit 1; }
[[ "$(installed_build)" == "$second" ]] || { echo "error: installed maxd does not report $second" >&2; exit 1; }
expect_install "$changed" current "$second"
echo "Changed engine replaced the installed one; reinstalling the same bundle was a no-op."

# A bundle whose engine knows fewer migrations than the database is refused before the switch:
# the database moves one schema past the installed engine, and an otherwise newer bundle with
# that engine's migrations must leave the installed tree and its receipt alone.
schema="$(env -i HOME="$home" PATH="/usr/bin:/bin" "$engine/.venv/bin/maxd" --schema-version)"
[[ "$schema" =~ ^[0-9]+$ ]] || { echo "error: maxd --schema-version printed '$schema'" >&2; exit 1; }
"$python" -I - "$root/maxd.sqlite3" "$((schema + 1))" <<'PY'
import sqlite3
import sys
from contextlib import closing
with closing(sqlite3.connect(sys.argv[1])) as connection:
    connection.execute(f"PRAGMA user_version = {int(sys.argv[2])}")
PY
older="$scratch/older engine"
cp -R "$changed" "$older"
printf '\n# install-smoke: engine older than the database\n' >> "$older/src/maxd/__init__.py"
third="$(/bin/bash "$repo/apps/scripts/engine_build_id.sh" "$older")"
printf '%s\n' "$third" > "$older/src/maxd/build-id"
tree="$(stat -f %i "$engine")"
output="$("$scratch/install" "$uv" "$older" "$home" "$root")"
[[ "$output" == "refused $third $schema $((schema + 1))" ]] \
    || { echo "error: expected a refusal of $third, got '$output'" >&2; exit 1; }
[[ "$(stat -f %i "$engine")" == "$tree" && "$(cat "$engine/.max-version")" == "$second" ]] \
    || { echo "error: a refused bundle replaced the engine" >&2; exit 1; }
echo "Updater decision: $output; an engine older than the database was not installed."
