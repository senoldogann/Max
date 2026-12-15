#!/bin/bash
# The rollback leg of upgrade-smoke.sh (task 394, part 3 of task 364):
# after OLD is seeded, a planted NEW whose engine reports a build id
# that is not its own fails the app's health verdict, the installer
# rolls back as the app does, and the same verify that runs after the
# real upgrade runs on the restored OLD data. Sourced, not run; the
# caller has seeded OLD and set $schema_before, and the real update
# leg then proceeds from the restored OLD, which also proves a good
# update still installs after a rolled-back failure.
# shellcheck disable=SC2154 # globals are set by upgrade-smoke.sh.

# plant_failing_new: a copy of NEW's bundled engine whose
# read_engine_build reports a fixed wrong id, so the installer
# installs it under its honest planted id, the engine runs and
# migrates for real, and /v1/version fails the app's build-match
# rule. Patching the source alone would not fail the verdict: the
# installer's expectation and the engine's report both come from the
# build-id file, so they must be made to disagree. Sets
# $planted_engine and $planted_build.
plant_failing_new() {
    planted_engine="$scratch/planted engine"
    cp -R "$new_app/Contents/Resources/engine" "$planted_engine" \
        || fail "copying NEW's engine for the planted build"
    "$python" -I - "$planted_engine/src/maxd/build.py" <<'PY' \
        || fail "planting the wrong build report in build.py"
import sys
from pathlib import Path

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")
planted = '    return "' + "0" * 64 + '"\n'
if text.count("    return build\n") != 1:
    raise SystemExit("build.py does not hold exactly one 'return build' to plant over")
path.write_text(text.replace("    return build\n", planted), encoding="utf-8")
PY
    planted_build="$(/bin/bash "$repo/apps/scripts/engine_build_id.sh" "$planted_engine")" \
        || fail "hashing the planted engine tree"
    printf '%s\n' "$planted_build" >"$planted_engine/src/maxd/build-id" \
        || fail "writing the planted build id"
    [[ "$planted_build" != "$old_build" && "$planted_build" != "$new_build" ]] \
        || fail "planted build $planted_build collides with OLD or NEW; nothing to roll back"
}

rollback_leg() {
    local output backup_name verdict planted_schema
    plant_failing_new
    output="$(run_install "$new_app/Contents/Helpers/uv" "$planted_engine")" \
        || fail "installing the planted NEW: the installer exited with status $?"
    [[ "$output" == "installed $planted_build" ]] \
        || fail "installing the planted NEW: expected 'installed $planted_build', got '$output'"
    # Whether the rollback restores the database at all depends on
    # this: the app restores only a store the failed engine migrated
    # past the recorded version, so a NEW with no new migration
    # leaves the database in place (EngineRollback's database step).
    planted_schema="$(env -i HOME="$home" PATH="/usr/bin:/bin" \
        "$engine/.venv/bin/maxd" --schema-version)" \
        || fail "asking the planted NEW for its schema version"
    [[ "$planted_schema" =~ ^[0-9]+$ && "$planted_schema" -ge "$schema_before" ]] \
        || fail "planted NEW schema $planted_schema, expected at least $schema_before"
    [[ -f "$root/.engine-install-verifying" ]] \
        || fail "install marker was not written for the planted NEW"
    backup_name="$(cat "$engine/.max-database-backup" 2>/dev/null || true)"
    [[ -n "$backup_name" && -f "$root/backups/$backup_name" ]] \
        || fail "database backup was not recorded for the planted NEW"
    [[ "$(schema_of "$root/backups/$backup_name")" == "$schema_before" ]] \
        || fail "planted NEW's backup is not at the pre-upgrade schema $schema_before"
    check "planted NEW installed pending, backup taken at the old schema"

    # The planted engine serves and migrates for real; only its
    # reported build is wrong, so the verdict fails on the app's
    # build-match rule and nothing else.
    start_engine "$scratch/new-script.json"
    wait_health || fail "planted NEW did not answer its health check (daemon log above)"
    verdict="$scratch/planted-verdict.log"
    if "$python" "$seed" check --base-url "$endpoint" \
        --token-file "$root/local-device-token" --expect-api "$new_api" \
        --expect-build "$planted_build" >"$verdict" 2>&1; then
        cat "$verdict" >&2
        fail "planted NEW passed the health verdict; the plant no longer fails it"
    fi
    grep -q '^FAIL - version reports the expected build' "$verdict" || {
        cat "$verdict" >&2
        fail "planted NEW failed the verdict for another reason than its reported build"
    }
    stop_engine || fail "stopping the planted NEW after its failed verdict"
    check "planted NEW failed the health verdict on its reported build"

    output="$(rollback_install "$planted_build")" \
        || fail "rolling back the planted NEW: the rollback exited with status $?"
    if [[ "$planted_schema" -gt "$schema_before" ]]; then
        [[ "$output" == "rolled-back true database-replaced-"* ]] \
            || fail "rolling back the planted NEW: expected the previous engine and a replaced database, got '$output'"
    else
        [[ "$output" == "rolled-back true none" ]] \
            || fail "rolling back the planted NEW: expected the previous engine and no database restore at the same schema, got '$output'"
    fi
    [[ "$(cat "$engine/.max-version")" == "$old_build" ]] \
        || fail "install receipt is not OLD's build after the rollback"
    [[ ! -e "$root/.engine-install-verifying" ]] \
        || fail "install marker survived the rollback"
    [[ "$(cat "$root/.engine-failed-version" 2>/dev/null || true)" == "$planted_build" ]] \
        || fail "failed-build receipt does not name the planted build"
    [[ "$(schema_of "$root/maxd.sqlite3")" == "$schema_before" ]] \
        || fail "database after the rollback is not at the pre-upgrade schema $schema_before"
    if [[ "$planted_schema" -gt "$schema_before" ]]; then
        check "rollback restored OLD's engine and database, marker cleared"
    else
        check "rollback restored OLD's engine, database kept at the same schema, marker cleared"
    fi
    # Known gap, stated not fixed (task 394): when the database is
    # restored, the backup is the rollback target, so a tightening
    # made while the failed engine served is lost with the rest of
    # its writes; at the same schema nothing is restored and it is
    # kept instead.
    echo "skip - a policy change made between the backup and the rollback is lost" \
        "when the database is restored, and a lost tightening is a loosening;" \
        "it is kept when NEW adds no migration; the window is the failed engine" \
        "serving before its health verdict"

    # OLD serves the restored data and every seeded field compares,
    # the explicit Ask and Block choices included: the same verify
    # the real upgrade leg runs, against OLD's build and API.
    start_engine "$scratch/old-script.json"
    wait_health || fail "OLD did not answer its health check after the rollback (daemon log above)"
    "$python" "$seed" check --base-url "$endpoint" \
        --token-file "$root/local-device-token" --expect-api "$old_api" \
        --expect-build "$old_build" || fail "OLD's version verdict after the rollback"
    "$python" "$seed" verify --base-url "$endpoint" \
        --token-file "$root/local-device-token" --manifest "$manifest" \
        --paired-token-file "$paired_token" --expect-api "$old_api" \
        --tailnet-port "$tailnet" --expect-build "$old_build" \
        --data-dir "$root" || fail "verifying the rolled-back data"
    stop_engine || fail "stopping OLD after verifying the rollback"
    check "rollback lost nothing: OLD verifies against the seeded manifest"
}
