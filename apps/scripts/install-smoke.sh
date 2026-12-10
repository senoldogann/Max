#!/bin/bash
# Smoke the bundled uv and installed entry point without using the owner's daemon, data, or model.
set -euo pipefail

app="${1:?Usage: apps/scripts/install-smoke.sh /path/to/Max.app}"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
app="$(cd "$app" && pwd)"
uv="$app/Contents/Helpers/uv"
source="$app/Contents/Resources/engine"
scratch="$(mktemp -d)"
pid=
cleanup() {
    if [[ -n "$pid" ]]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    fi
    rm -rf "$scratch"
}
trap cleanup EXIT
home="$scratch/test home"
root="$home/Library/Application Support/Max"
stage="$root/engine.new"
mkdir -p "$root" "$scratch/logs"
cp -R "$source" "$stage"

# Products and the smoke run exactly the same Swift command builder.
swiftc "$repo/apps/MaxKit/Sources/MaxKit/Agent/EngineInstallCommand.swift" \
    "$repo/apps/scripts/EngineInstallSmoke.swift" -o "$scratch/sync"
"$uv" --version
"$scratch/sync" "$uv" "$stage" "$home" "$root" "$(cat "$stage/.python-version")"
mv "$stage" "$root/engine"
engine="$root/engine"
python="$engine/.venv/bin/python"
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
import runpy
import sys
from dataclasses import replace
from unittest.mock import patch
from maxd.settings import Settings

settings = replace(Settings.from_env(), port=int(sys.argv[1]))
with patch.object(Settings, "from_env", return_value=settings):
    runpy.run_path(sys.argv[2], run_name="__main__")
PY
pid=$!
endpoint="http://127.0.0.1:$port"
for _ in $(seq 1 60); do
    if kill -0 "$pid" 2>/dev/null && [[ -s "$root/local-device-token" ]] \
        && health="$(curl --noproxy '*' -fsS --max-time 1 "$endpoint/v1/health" 2>/dev/null)"; then
        version="$(curl --noproxy '*' -fsS --max-time 1 \
            -H "Authorization: Bearer $(cat "$root/local-device-token")" "$endpoint/v1/version")"
        published="$(/usr/bin/awk -F '"' '/^version = "/ { print $2; exit }' "$engine/pyproject.toml")"
        "$python" - "$health" "$version" "$published" <<'PY'
import json
import sys
health, version = map(json.loads, sys.argv[1:3])
assert health == {"status": "ok"}, health
assert version["engine_version"] == sys.argv[3] and version["api_version"] >= 1, version
print(f"Relocated maxd: health {health['status']}; version {version['engine_version']}; API {version['api_version']}")
PY
        cmp "$root/SOUL.md" "$engine/src/maxd/defaults/SOUL.md"
        cmp "$root/MEMORY.md" "$engine/src/maxd/defaults/MEMORY.md"
        echo "Both packaged memory templates seeded; no live provider call."
        exit 0
    fi
    sleep 0.25
done
cat "$scratch/daemon.log" >&2
exit 1
