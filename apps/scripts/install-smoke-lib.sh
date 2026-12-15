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
# layout, decision, database backup, install marker and rollback.
compile_install_helper() {
    local kit="$repo/apps/MaxKit/Sources/MaxKit/Agent"
    swiftc "$kit/EngineInstallCommand.swift" "$kit/EngineInstallLayout.swift" \
        "$kit/EngineBuild.swift" "$kit/EngineSchemaGuard.swift" \
        "$kit/EngineDatabaseSchema.swift" "$kit/EngineDatabaseBackup.swift" \
        "$kit/EngineDatabaseRestore.swift" \
        "$kit/EngineInstallMarker.swift" "$kit/EngineInstallPhase.swift" \
        "$kit/EngineInstallFlush.swift" \
        "$kit/EngineRollback.swift" "$kit/EngineRollbackRun.swift" \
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

# rollback_install <failed build>: the app's rollback after a failed
# health verdict, with the engine stopped (task 394). Prints
# "rolled-back <previous engine in place> <replaced database folder>".
rollback_install() {
    "$install_helper" rollback "$root" "$1"
}

# schema_of <store>: its PRAGMA user_version, read with the installed
# engine's Python (the host's can be older than the smoke needs) and
# without writing the store, as the app reads it
# (EngineDatabaseSchema): through SQLite read-only while a -wal sits
# beside it, from the file header when it was closed cleanly, because
# a read-only connection cannot open a logless WAL store.
schema_of() {
    "$python" -I - "$1" <<'PY'
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from urllib.parse import quote

store = Path(sys.argv[1])
if not store.is_file():
    raise SystemExit(f"no store at {store}")
if Path(f"{store}-wal").exists():
    uri = f"file:{quote(str(store))}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        print(connection.execute("PRAGMA user_version").fetchone()[0])
else:
    header = store.read_bytes()[:100]
    if len(header) != 100 or header[:16] != b"SQLite format 3\0":
        raise SystemExit(f"{store} is not a SQLite database")
    print(int.from_bytes(header[60:64], "big"))
PY
}

# stop_engine: SIGTERM, up to 30 s to exit, then SIGKILL and a nonzero
# return so the caller can fail the check instead of hanging or passing
# silently. A zombie child counts as stopped (kill -0 still sees it).
stop_engine() {
    local stopped=1 _
    if [[ -n "$pid" ]]; then
        kill "$pid" 2>/dev/null || true
        for _ in $(seq 1 120); do
            kill -0 "$pid" 2>/dev/null || break
            case "$(ps -o stat= -p "$pid" 2>/dev/null)" in
                *Z* | "") break ;;
            esac
            sleep 0.25
        done
        if kill -0 "$pid" 2>/dev/null; then
            case "$(ps -o stat= -p "$pid" 2>/dev/null)" in
                *Z* | "") ;;
                *)
                    kill -9 "$pid" 2>/dev/null || true
                    echo "error: engine did not stop within 30 s; killed it" >&2
                    stopped=0
                    ;;
            esac
        fi
        wait "$pid" 2>/dev/null || true
        pid=
    fi
    # The port must be free before the next start, or its health check
    # could be answered by the engine that is still shutting down.
    if [[ -n "${port:-}" ]]; then
        local answering=1
        for _ in $(seq 1 40); do
            if ! curl --noproxy '*' -fsS --max-time 1 "http://127.0.0.1:$port/v1/health" \
                >/dev/null 2>&1; then
                answering=0
                break
            fi
            sleep 0.25
        done
        if [[ "$answering" == 1 ]]; then
            echo "error: port $port still answers /v1/health after the engine stopped" >&2
            stopped=0
        fi
    fi
    [[ "$stopped" == 1 ]]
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
    [[ "$port" =~ ^[0-9]+$ && "$tailnet" =~ ^[0-9]+$ && "$port" != "$tailnet" ]] || return 1
    endpoint="http://127.0.0.1:$port"
}

# start_engine <scripted-provider file, or empty for no provider call>:
# the installed engine on the reserved ports, in the scratch HOME. With a
# script file it runs the scripted test provider; without one it runs
# the default provider name with a placeholder executable, so schedules
# can be stored (a scripted engine refuses them) and nothing is called.
# TZ=UTC in both forms: stable-20261211 gates its daily ideas job on
# the UTC day and hour, later engines on the local day and hour, so both
# must agree on "today" or a morning run turns red on the clock, not on
# data loss (task 364 round 4). This relies on the engine reading its
# zone from TZ; an engine that took the system zone instead would
# disagree with the other build near midnight and in the morning gate.
start_engine() {
    local script_file="$1"
    if [[ -n "$script_file" ]]; then
        env -i HOME="$home" PATH="/usr/bin:/bin:/usr/sbin:/sbin" TZ=UTC MAX_DATA_DIR="$root" \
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
        env -i HOME="$home" PATH="/usr/bin:/bin:/usr/sbin:/sbin" TZ=UTC MAX_DATA_DIR="$root" \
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
    # No job notice when stop_engine kills it: bash 3.2 prints
    # "Terminated: 15" with the whole heredoc at the next prompt check
    # (task 364 re-check N7). wait still reaps the child.
    disown "$pid" 2>/dev/null || true
}

# The app's health verdict polls for 30 s (EngineHealthCheck.verify);
# the smoke gives the engine the same time to come up.
wait_health() {
    local _
    for _ in $(seq 1 120); do
        if kill -0 "$pid" 2>/dev/null && [[ -s "$root/local-device-token" ]] \
            && curl --noproxy '*' -fsS --max-time 1 "$endpoint/v1/health" >/dev/null 2>&1; then
            return 0
        fi
        sleep 0.25
    done
    cat "$scratch/daemon.log" >&2
    return 1
}
