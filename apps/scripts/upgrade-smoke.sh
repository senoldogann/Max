#!/bin/bash
# Upgrade the shipped package from the last stable build with real-shaped
# data (task 364, part 2): install OLD.app the way the Mac app does, seed
# it through its public API, run the real update path to NEW.app (build-id
# decision, schema guard, database backup, install marker, receipt), start
# NEW and check that nothing was lost. Everything lives under a scratch
# HOME; the owner's daemon, data, launchd job, Keychain and providers are
# never touched. One line per check; the first failure stops the script.
#
# Usage: apps/scripts/upgrade-smoke.sh /path/to/OLD.app /path/to/OLD-checkout /path/to/NEW.app
#
# OLD is the newest stable-YYYYMMDD tag built by the same script that
# built NEW, and OLD-checkout is a checkout of that tag; no binary is
# stored in the repo. NEW is built from this checkout. Each build is
# installed by its own installer code, as in the product, where OLD was
# installed by OLD's app: OLD's install helper is compiled from
# OLD-checkout, NEW's from this checkout.
#
# Supported OLD revisions: stable-20261211 (3f9814dd) and later. Two
# installer generations exist:
#   - with apps/scripts/install-smoke-lib.sh (after stable-20261211): the
#     helper is compiled by that revision's compile_install_helper, leaves
#     the tree pending and is finished by its own finish form;
#   - before it (stable-20261211): install-smoke.sh compiles
#     EngineInstallSmoke.swift with EngineInstallCommand.swift,
#     EngineInstallLayout.swift and EngineBuild.swift, and the helper
#     finishes the install itself (no schema guard, marker or finish form).
# Any older revision stops the script with an error.
#
# The failure half (an update that fails at each step leaves OLD running)
# is part 3, after the rollback hooks of task 347; the CI job is part 4,
# after task 209.
set -euo pipefail

usage="Usage: apps/scripts/upgrade-smoke.sh /path/to/OLD.app /path/to/OLD-checkout /path/to/NEW.app"
old_app="${1:?$usage}"
old_repo="${2:?$usage}"
new_app="${3:?$usage}"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
old_app="$(cd "$old_app" && pwd)"
old_repo="$(cd "$old_repo" && pwd)"
new_app="$(cd "$new_app" && pwd)"
scratch="$(mktemp -d)"
# shellcheck source=install-smoke-lib.sh
source "$repo/apps/scripts/install-smoke-lib.sh"
smoke_setup
cleanup() {
    stop_engine
    if [[ "${UPGRADE_SMOKE_KEEP:-}" == 1 ]]; then
        echo "scratch kept at $scratch" >&2
    else
        rm -rf "$scratch"
    fi
}
trap cleanup EXIT

check() {
    echo "ok - $1"
}

fail() {
    echo "FAIL - $1" >&2
    exit 1
}

# bundled_build_id <checkout>: the build id bundle_engine.sh gives that
# checkout's engine (tracked engine/src/maxd plus the three project files).
bundled_build_id() {
    local tree="$scratch/bundled-$RANDOM" path
    mkdir -p "$tree/src"
    cp "$1/engine/pyproject.toml" "$1/engine/uv.lock" "$1/engine/.python-version" "$tree/"
    while IFS= read -r -d '' path; do
        [[ -f "$1/$path" && ! -L "$1/$path" ]] || continue
        mkdir -p "$(dirname "$tree/${path#engine/}")"
        cp "$1/$path" "$tree/${path#engine/}"
    done < <(git -C "$1" ls-files -z -- engine/src/maxd)
    /bin/bash "$repo/apps/scripts/engine_build_id.sh" "$tree"
    rm -rf "$tree"
}

# Compile OLD's install helper from OLD's checkout the way that revision's
# install-smoke.sh does; sets old_helper and old_generation (lib|legacy).
compile_old_install_helper() {
    local scripts="$old_repo/apps/scripts" kit="$old_repo/apps/MaxKit/Sources/MaxKit/Agent"
    local revision
    revision="$(git -C "$old_repo" rev-parse --short HEAD)"
    mkdir -p "$scratch/old"
    if [[ -f "$scripts/install-smoke-lib.sh" ]]; then
        grep -q '^compile_install_helper()' "$scripts/install-smoke-lib.sh"             || fail "OLD checkout $revision: install-smoke-lib.sh has no compile_install_helper"
        # A separate shell, so OLD's functions never replace NEW's here.
        repo="$old_repo" scratch="$scratch/old" /bin/bash -c \
            'set -euo pipefail; source "$1"; compile_install_helper' _ "$scripts/install-smoke-lib.sh"
        old_generation=lib
    elif [[ -f "$scripts/EngineInstallSmoke.swift" ]]         && ! grep -q '"finish"' "$scripts/EngineInstallSmoke.swift"         && grep -q 'EngineInstallSmoke.swift' "$scripts/install-smoke.sh"; then
        swiftc "$kit/EngineInstallCommand.swift" "$kit/EngineInstallLayout.swift" "$kit/EngineBuild.swift" \
            "$scripts/EngineInstallSmoke.swift" -o "$scratch/old/install"
        old_generation=legacy
    else
        fail "OLD checkout $revision is older than stable-20261211 or has an unknown installer; supported: stable-20261211 (3f9814dd) and later"
    fi
    old_helper="$scratch/old/install"
}

# OLD's installer settles its own tree (legacy) or is finished by its own
# finish form after the health verdict (lib), the order of OLD's app.
finish_old_install() {
    if [[ "$old_generation" == lib ]]; then
        "$old_helper" finish "$root" >/dev/null
    fi
}

compile_install_helper
seed="$repo/engine/scripts/seed_upgrade_data.py"
manifest="$scratch/manifest.json"
paired_token="$scratch/paired-token"
old_build="$(cat "$old_app/Contents/Resources/engine/src/maxd/build-id")"
new_build="$(cat "$new_app/Contents/Resources/engine/src/maxd/build-id")"
[[ "$old_build" != "$new_build" ]] \
    || fail "OLD and NEW have the same build id ($old_build); nothing to upgrade"

compile_old_install_helper
[[ "$(bundled_build_id "$old_repo")" == "$old_build" ]] \
    || fail "OLD checkout $(git -C "$old_repo" rev-parse --short HEAD) does not match OLD.app (build $old_build)"

# Install OLD with OLD's own installer, as OLD's app did, then seed it.
output="$("$old_helper" "$old_app/Contents/Helpers/uv" "$old_app/Contents/Resources/engine" "$home" "$root")" \
    || fail "installing OLD: the installer exited with status $?"
[[ "$output" == "installed $old_build" ]] || fail "installing OLD: expected 'installed $old_build', got '$output'"
check "OLD installed ($old_build)"
# The seed script is standard-library only and runs under the installed
# engine's own Python: the host's python3 can be older than the script
# needs (3.9 on a stock Mac).
"$python" "$seed" script old >"$scratch/old-script.json"
"$python" "$seed" script new >"$scratch/new-script.json"
reserve_ports
start_engine "$scratch/old-script.json"
wait_health || fail "OLD did not answer its health check (daemon log above)"
finish_old_install
"$python" "$seed" seed --skip-schedules --base-url "$endpoint" \
    --token-file "$root/local-device-token" --manifest "$manifest" \
    --paired-token-file "$paired_token" || fail "seeding OLD"
stop_engine
# A scripted engine refuses to store schedules, so they are seeded in a
# second start of OLD under its real provider name; nothing fires and
# no provider is called (placeholder executable).
start_engine ""
wait_health || fail "OLD did not answer its health check under its real provider name (daemon log above)"
"$python" "$seed" seed-schedules --base-url "$endpoint" \
    --token-file "$root/local-device-token" --manifest "$manifest" \
    || fail "seeding schedules on OLD"
stop_engine
check "OLD seeded with real-shaped data"

schema_before="$("$python" -I - "$root/maxd.sqlite3" <<'PY'
import sqlite3
import sys
from contextlib import closing
with closing(sqlite3.connect(sys.argv[1])) as connection:
    print(connection.execute("PRAGMA user_version").fetchone()[0])
PY
)"

# fail_update <reason>: the update to NEW did not install; says whether
# OLD is still the installed engine, as the app promises.
fail_update() {
    local receipt
    receipt="$(cat "$engine/.max-version" 2>/dev/null || echo none)"
    if [[ "$receipt" == "$old_build" && "$(stat -f %i "$engine")" == "$old_tree" ]]; then
        fail "update to NEW: $1; OLD is still the installed engine"
    fi
    fail "update to NEW: $1, and OLD's engine tree is no longer the installed one (receipt $receipt)"
}

# The real update path to NEW, with the engine stopped.
old_tree="$(stat -f %i "$engine")"
output="$(run_install "$new_app/Contents/Helpers/uv" "$new_app/Contents/Resources/engine")" \
    || fail_update "the installer exited with status $? before reporting a decision"
[[ "$output" != refused* ]] \
    || fail_update "the schema guard refused NEW, whose engine knows fewer migrations than the database ($output)"
[[ "$output" == "installed $new_build" ]] || fail "updating to NEW: expected 'installed $new_build', got '$output'"
[[ "$(cat "$engine/.max-version")" == "$new_build" ]] \
    || fail "install receipt is not the new build"
check "update installed NEW and the receipt reports it"
[[ -f "$root/.engine-install-verifying" ]] || fail "install marker was not written"
backup_name="$(cat "$engine/.max-database-backup" 2>/dev/null || true)"
[[ -n "$backup_name" && -f "$root/backups/$backup_name" ]] \
    || fail "database backup was not recorded"
backup_schema="$("$python" -I - "$root/backups/$backup_name" <<'PY'
import sqlite3
import sys
from contextlib import closing
with closing(sqlite3.connect(sys.argv[1])) as connection:
    print(connection.execute("PRAGMA user_version").fetchone()[0])
PY
)"
[[ "$backup_schema" == "$schema_before" ]] \
    || fail "backup schema $backup_schema is not the pre-upgrade schema $schema_before"
check "database backup taken before the switch, at the old schema"

# Start NEW and verify the seeded data survived.
start_engine "$scratch/new-script.json"
wait_health || fail "NEW did not answer its health check after the update (daemon log above)"
finish_install
[[ ! -e "$root/.engine-install-verifying" ]] || fail "install marker survived the finish"
check "NEW started, health verdict in, marker cleared"
"$python" "$seed" verify --base-url "$endpoint" \
    --token-file "$root/local-device-token" --manifest "$manifest" \
    --paired-token-file "$paired_token" --expect-build "$new_build" \
    || fail "verifying the upgraded data"
stop_engine

schema_after="$("$python" -I - "$root/maxd.sqlite3" <<'PY'
import sqlite3
import sys
from contextlib import closing
with closing(sqlite3.connect(sys.argv[1])) as connection:
    print(connection.execute("PRAGMA user_version").fetchone()[0])
PY
)"
new_schema="$(env -i HOME="$home" PATH="/usr/bin:/bin" "$engine/.venv/bin/maxd" --schema-version)"
[[ "$schema_after" == "$new_schema" && "$schema_after" -ge "$schema_before" ]] \
    || fail "database schema $schema_after, expected NEW's $new_schema (was $schema_before)"
check "every migration ran: schema $schema_before -> $schema_after"

# The upgraded schema equals a fresh install's schema.
fresh_home="$scratch/fresh home"
fresh_root="$fresh_home/Library/Application Support/Max"
mkdir -p "$fresh_root"
saved_home="$home" saved_root="$root" saved_engine="$engine" saved_python="$python"
home="$fresh_home" root="$fresh_root" engine="$fresh_root/engine" python="$engine/.venv/bin/python"
output="$(run_install "$new_app/Contents/Helpers/uv" "$new_app/Contents/Resources/engine")" \
    || fail "fresh install of NEW: the installer exited with status $?"
[[ "$output" == "installed $new_build" ]] || fail "fresh install of NEW: got '$output'"
start_engine "$scratch/new-script.json"
wait_health || fail "fresh NEW did not answer its health check (daemon log above)"
finish_install
stop_engine
home="$saved_home" root="$saved_root" engine="$saved_engine" python="$saved_python"
"$python" -I - "$root/maxd.sqlite3" "$fresh_root/maxd.sqlite3" <<'PY' \
    || fail "upgraded schema differs from a fresh install's schema"
import sqlite3
import sys
from contextlib import closing

def schema(path):
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
        ).fetchall()
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    return version, rows

upgraded, fresh = schema(sys.argv[1]), schema(sys.argv[2])
if upgraded != fresh:
    only_upgraded = [row for row in upgraded[1] if row not in fresh[1]]
    only_fresh = [row for row in fresh[1] if row not in upgraded[1]]
    print(f"schema versions: upgraded {upgraded[0]}, fresh {fresh[0]}", file=sys.stderr)
    for row in only_upgraded:
        print(f"only upgraded: {row}", file=sys.stderr)
    for row in only_fresh:
        print(f"only fresh: {row}", file=sys.stderr)
    raise SystemExit(1)
PY
check "upgraded schema equals a fresh install's schema"

# Idempotent: running the update again changes nothing.
tree="$(stat -f %i "$engine")"
output="$(run_install "$new_app/Contents/Helpers/uv" "$new_app/Contents/Resources/engine")" \
    || fail "second update: the installer exited with status $?"
[[ "$output" == "current $new_build" ]] || fail "second update: expected 'current $new_build', got '$output'"
[[ "$(stat -f %i "$engine")" == "$tree" && "$(cat "$engine/.max-version")" == "$new_build" ]] \
    || fail "second update replaced the engine or its receipt"
check "upgrade is idempotent"

# One chat round on NEW, after every manifest check (it adds a message).
start_engine "$scratch/new-script.json"
wait_health || fail "NEW did not answer its health check for the chat round (daemon log above)"
"$python" "$seed" verify --base-url "$endpoint" \
    --token-file "$root/local-device-token" --manifest "$manifest" \
    --paired-token-file "$paired_token" --expect-build "$new_build" --chat \
    || fail "chat round on NEW"
stop_engine
check "upgrade smoke passed: $old_build -> $new_build"
