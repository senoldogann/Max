#!/bin/bash
# Shared pieces of install-smoke.sh and upgrade-smoke.sh (task 364): the
# compiled updater helper, the scratch layout and starting the installed
# engine without the owner's daemon, data, launchd job or a real provider.
# Sourced, not run. The caller sets $repo and $scratch, calls smoke_setup,
# and owns cleanup; $pid is the running engine, if any.
# shellcheck disable=SC2154 # $repo and $scratch are set by the caller.

smoke_setup() {
    home="$scratch/test home"
    root="$home/Library/Application Support/Max"
    engine="$root/engine"
    python="$engine/.venv/bin/python"
    logs="$scratch/logs"
    pid=
    mkdir -p "$root" "$logs"
}

# Products and the smokes run exactly the same Swift command builder,
# layout, decision, database backup and install marker.
compile_install_helper() {
    local kit="$repo/apps/MaxKit/Sources/MaxKit/Agent"
    swiftc "$kit/EngineInstallCommand.swift" "$kit/EngineInstallLayout.swift" \
        "$kit/EngineBuild.swift" "$kit/EngineSchemaGuard.swift" \
        "$kit/EngineDatabaseSchema.swift" "$kit/EngineDatabaseBackup.swift" \
        "$kit/EngineInstallMarker.swift" \
        "$repo/apps/scripts/EngineInstallSmoke.swift" -o "$scratch/install"
    install_helper="$scratch/install"
}

# run_install <uv> <bundled engine source>: the updater decision, printed
# as "installed|current|refused ...". An installed tree stays pending,
# with its marker, until finish_install: that is the app's order, where
# the health verdict comes before the finish.
run_install() {
    "$install_helper" "$1" "$2" "$home" "$root"
}

finish_install() {
    "$install_helper" finish "$root" >/dev/null
}

stop_engine() {
    if [[ -n "$pid" ]]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
        pid=
    fi
    # The port must be free before the next start, or its health check
    # could be answered by the engine that is still shutting down.
    if [[ -n "${port:-}" ]]; then
        local _
        for _ in $(seq 1 40); do
            curl --noproxy '*' -fsS --max-time 1 "http://127.0.0.1:$port/v1/health" \
                >/dev/null 2>&1 || break
            sleep 0.25
        done
    fi
}

reserve_ports() {
    # Reserve distinct loopback ports for the fixture; production keeps 8770/8771.
    read -r port tailnet < <("$python" - <<'PY'
import socket
with socket.socket() as primary, socket.socket() as secondary:
    primary.bind(("127.0.0.1", 0))
    secondary.bind(("127.0.0.1", 0))
    print(primary.getsockname()[1], secondary.getsockname()[1])
PY
    )
    endpoint="http://127.0.0.1:$port"
}

# start_engine <scripted-provider file, or empty for no provider call>:
# the installed engine on the reserved ports, in the scratch HOME. With a
# script file it runs the scripted test provider; without one it runs
# the default provider name with a placeholder executable, so schedules
# can be stored (a scripted engine refuses them) and nothing is called.
start_engine() {
    local script_file="$1"
    if [[ -n "$script_file" ]]; then
        env -i HOME="$home" PATH="/usr/bin:/bin:/usr/sbin:/sbin" MAX_DATA_DIR="$root" \
            MAX_LOG_DIR="$logs" MAX_TEST_MODE=1 MAX_PROVIDER=scripted \
            MAX_SCRIPTED_PROVIDER_FILE="$script_file" MAX_TAILNET_PORT="$tailnet" \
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
    else
        env -i HOME="$home" PATH="/usr/bin:/bin:/usr/sbin:/sbin" MAX_DATA_DIR="$root" \
            MAX_LOG_DIR="$logs" MAX_CLAUDE_PATH=/usr/bin/true \
            MAX_TAILNET_PORT="$tailnet" \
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
    fi
    pid=$!
}

wait_health() {
    local _
    for _ in $(seq 1 60); do
        if kill -0 "$pid" 2>/dev/null && [[ -s "$root/local-device-token" ]] \
            && curl --noproxy '*' -fsS --max-time 1 "$endpoint/v1/health" >/dev/null 2>&1; then
            return 0
        fi
        sleep 0.25
    done
    cat "$scratch/daemon.log" >&2
    return 1
}
