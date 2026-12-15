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
# OLD is a stable-YYYYMMDD tag (normally the newest) built by the script that
# built NEW, and OLD-checkout is a clean checkout of that tag (checked:
# the tag must name HEAD and apps/ and engine/ must be unmodified); no
# binary is stored in the repo. NEW is built from this checkout. Each
# build is installed by its own installer code, as in the product, where
# OLD was installed by OLD's app: OLD's install helper is compiled from
# OLD-checkout, NEW's from this checkout. The health verdict is the
# app's: /v1/health plus /v1/version reporting the build and the API
# version that build's app expects (read from its ApiCompatibility.swift,
# never hard-coded, so the API 4 bump needs no edit here). settings.json
# is written before OLD first starts, because a settings PUT restarts
# the engine; verify compares the values the file holds.
#
# Supported OLD revisions: stable-20261211 (3f9814dd) and later. Two
# installer generations exist:
#   - with apps/scripts/install-smoke-lib.sh (after stable-20261212): the
#     helper is compiled by that revision's compile_install_helper, leaves
#     the tree pending and is finished by its own finish form;
#   - before it (stable-20261211 and stable-20261212): install-smoke.sh compiles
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
    stop_engine || true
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

# expected_api <checkout>: the API version that checkout's app expects,
# ClientVersion.current in its ApiCompatibility.swift.
expected_api() {
    local file="$1/apps/MaxKit/Sources/MaxKit/API/ApiCompatibility.swift" version
    version="$(sed -n 's/.*static let current = ClientVersion(apiVersion: \([0-9][0-9]*\)).*/\1/p' \
        "$file" | head -1)"
    [[ "$version" =~ ^[0-9]+$ ]] \
        || fail "cannot read ClientVersion.current from $file"
    printf '%s\n' "$version"
}

# Compile OLD's install helper from OLD's checkout the way that revision's
# install-smoke.sh does; sets old_helper and old_generation (lib|legacy).
compile_old_install_helper() {
    local scripts="$old_repo/apps/scripts" kit="$old_repo/apps/MaxKit/Sources/MaxKit/Agent"
    local revision
    revision="$(git -C "$old_repo" rev-parse --short HEAD)"
    mkdir -p "$scratch/old"
    if [[ -f "$scripts/install-smoke-lib.sh" ]]; then
        grep -q '^compile_install_helper()' "$scripts/install-smoke-lib.sh" \
            || fail "OLD checkout $revision: install-smoke-lib.sh has no compile_install_helper"
        # A separate shell, so OLD's functions never replace NEW's here.
        repo="$old_repo" scratch="$scratch/old" /bin/bash -c \
            'set -euo pipefail; source "$1"; compile_install_helper' _ "$scripts/install-smoke-lib.sh" \
            || fail "compiling OLD's install helper ($revision)"
        old_generation=lib
    elif [[ -f "$scripts/EngineInstallSmoke.swift" ]] \
        && ! grep -q '"finish"' "$scripts/EngineInstallSmoke.swift" \
        && grep -q 'EngineInstallSmoke.swift' "$scripts/install-smoke.sh"; then
        # Legacy generation: compile exactly the files OLD's own
        # install-smoke.sh passes to swiftc, parsed from it. The file
        # list grew after stable-20261211 (schema guard), so a list
        # hard-coded here compiles a later OLD with missing symbols.
        local line token
        local files=()
        line="$(awk '/\\$/{sub(/\\$/,""); printf "%s", $0; next} {print}' \
            "$scripts/install-smoke.sh" \
            | grep -E '^[[:space:]]*swiftc[[:space:]]' | head -1)"
        [[ -n "$line" ]] || fail "OLD checkout $revision: no swiftc line in install-smoke.sh"
        for token in $line; do
            token="${token%\"}"
            token="${token#\"}"
            token="${token/\$kit/$kit}"
            token="${token/\$repo/$old_repo}"
            case "$token" in
                *.swift) files+=("$token") ;;
            esac
        done
        [[ ${#files[@]} -gt 0 ]] \
            || fail "OLD checkout $revision: install-smoke.sh passes no Swift files to swiftc"
        for token in "${files[@]}"; do
            [[ -f "$token" ]] \
                || fail "OLD checkout $revision: install-smoke.sh compiles $token, which is missing"
        done
        swiftc "${files[@]}" -o "$scratch/old/install" \
            || fail "compiling OLD's install helper ($revision)"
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

compile_install_helper || fail "compiling NEW's install helper"
seed="$repo/engine/scripts/seed_upgrade_data.py"
manifest="$scratch/manifest.json"
paired_token="$scratch/paired-token"
old_build="$(cat "$old_app/Contents/Resources/engine/src/maxd/build-id")" \
    || fail "reading OLD.app's engine build id"
new_build="$(cat "$new_app/Contents/Resources/engine/src/maxd/build-id")" \
    || fail "reading NEW.app's engine build id"
[[ "$old_build" != "$new_build" ]] \
    || fail "OLD and NEW have the same build id ($old_build); nothing to upgrade"
old_api="$(expected_api "$old_repo")"
new_api="$(expected_api "$repo")"

# OLD must be the tagged stable build, unmodified: matching the engine
# build id alone would let a checkout that differs under apps/ pass.
old_tag="$(git -C "$old_repo" describe --exact-match --tags --match 'stable-*' HEAD 2>/dev/null)" \
    || fail "OLD checkout is not at a stable-* tag; OLD is built from a stable tag (normally the newest)"
[[ -z "$(git -C "$old_repo" status --porcelain -- apps engine)" ]] \
    || fail "OLD checkout $old_tag has uncommitted changes under apps/ or engine/"

compile_old_install_helper
old_bundled="$(bundled_build_id "$old_repo")" || fail "hashing OLD checkout's engine tree"
[[ "$old_bundled" == "$old_build" ]] \
    || fail "OLD checkout $(git -C "$old_repo" rev-parse --short HEAD) does not match OLD.app (build $old_build)"

# Install OLD with OLD's own installer, as OLD's app did, then seed it.
output="$("$old_helper" "$old_app/Contents/Helpers/uv" "$old_app/Contents/Resources/engine" "$home" "$root")" \
    || fail "installing OLD: the installer exited with status $?"
[[ "$output" == "installed $old_build" ]] || fail "installing OLD: expected 'installed $old_build', got '$output'"
check "OLD installed ($old_tag, build $old_build, API $old_api)"
# settings.json as the owner would hold it, written before the first
# start: a settings PUT restarts the engine, so it cannot be seeded
# through the API mid-run. Verify compares the values the file holds.
printf '{"version": 1, "opencode_go_model": "seed-model"}\n' >"$root/settings.json" \
    || fail "writing the seed settings.json"
# The seed script is standard-library only and runs under the installed
# engine's own Python: the host's python3 can be older than the script
# needs (3.9 on a stock Mac).
"$python" "$seed" script old >"$scratch/old-script.json" || fail "printing the old provider script"
"$python" "$seed" script new >"$scratch/new-script.json" || fail "printing the new provider script"
reserve_ports || fail "reserving loopback ports"
start_engine "$scratch/old-script.json"
wait_health || fail "OLD did not answer its health check (daemon log above)"
"$python" "$seed" check --base-url "$endpoint" \
    --token-file "$root/local-device-token" --expect-api "$old_api" \
    --expect-build "$old_build" || fail "OLD's version verdict (the app would refuse this engine)"
finish_old_install || fail "finishing OLD's install"
"$python" "$seed" seed --base-url "$endpoint" \
    --token-file "$root/local-device-token" --manifest "$manifest" \
    --paired-token-file "$paired_token" --expect-api "$old_api" \
    --data-dir "$root" || fail "seeding OLD"
stop_engine || fail "stopping OLD after seeding"
# A scripted engine refuses to store schedules, so they are seeded in a
# second start of OLD under its real provider name. The schedules do
# not fire, and that start's daily ideas job finds today's slot taken
# by the seed's manual refresh (TZ=UTC in start_engine makes both
# engines agree on the day), so it adds no conversation and calls no
# provider; seed-schedules' snapshot compares the seeded ideas too.
start_engine ""
wait_health || fail "OLD did not answer its health check under its real provider name (daemon log above)"
"$python" "$seed" seed-schedules --base-url "$endpoint" \
    --token-file "$root/local-device-token" --manifest "$manifest" \
    --expect-api "$old_api" || fail "seeding schedules on OLD"
stop_engine || fail "stopping OLD after seeding schedules"
check "OLD seeded with real-shaped data"

schema_before="$("$python" -I - "$root/maxd.sqlite3" <<'PY'
import sqlite3
import sys
from contextlib import closing
with closing(sqlite3.connect(sys.argv[1])) as connection:
    print(connection.execute("PRAGMA user_version").fetchone()[0])
PY
)" || fail "reading the pre-upgrade database schema"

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
)" || fail "reading the database backup's schema"
[[ "$backup_schema" == "$schema_before" ]] \
    || fail "backup schema $backup_schema is not the pre-upgrade schema $schema_before"
check "database backup taken before the switch, at the old schema"

# Start NEW and verify the seeded data survived.
start_engine "$scratch/new-script.json"
wait_health || fail "NEW did not answer its health check after the update (daemon log above)"
# The app's verdict before the finish: build and API version as NEW's
# app expects them, or the install stays pending and is rolled back.
"$python" "$seed" check --base-url "$endpoint" \
    --token-file "$root/local-device-token" --expect-api "$new_api" \
    --expect-build "$new_build" || fail "NEW's version verdict (the app would roll this engine back)"
finish_install || fail "finishing NEW's install"
[[ ! -e "$root/.engine-install-verifying" ]] || fail "install marker survived the finish"
check "NEW started, health verdict in, marker cleared"
# Verify also checks IDENTITY.md (review-423): compared with the other
# memory files when OLD served it, else NEW's copy must be the template.
"$python" "$seed" verify --base-url "$endpoint" \
    --token-file "$root/local-device-token" --manifest "$manifest" \
    --paired-token-file "$paired_token" --expect-api "$new_api" \
    --tailnet-port "$tailnet" --expect-build "$new_build" \
    --data-dir "$root" || fail "verifying the upgraded data"
stop_engine || fail "stopping NEW after verifying"

schema_after="$("$python" -I - "$root/maxd.sqlite3" <<'PY'
import sqlite3
import sys
from contextlib import closing
with closing(sqlite3.connect(sys.argv[1])) as connection:
    print(connection.execute("PRAGMA user_version").fetchone()[0])
PY
)" || fail "reading the upgraded database schema"
new_schema="$(env -i HOME="$home" PATH="/usr/bin:/bin" "$engine/.venv/bin/maxd" --schema-version)" \
    || fail "asking NEW's engine for its schema version"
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
"$python" "$seed" check --base-url "$endpoint" \
    --token-file "$root/local-device-token" --expect-api "$new_api" \
    --expect-build "$new_build" || fail "fresh NEW's version verdict"
finish_install || fail "finishing the fresh install"
stop_engine || fail "stopping the fresh install"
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
"$python" "$seed" chat --base-url "$endpoint" \
    --token-file "$root/local-device-token" --manifest "$manifest" \
    --expect-api "$new_api" || fail "chat round on NEW"
stop_engine || fail "stopping NEW after the chat round"
check "upgrade smoke passed: $old_build -> $new_build"
