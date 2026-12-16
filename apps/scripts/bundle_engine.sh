#!/bin/bash
set -euo pipefail

# A compile-only check (the merge queue's batch build) sets MAX_SKIP_BUNDLE_ENGINE=1: it needs the
# app to compile, not the bundled engine. Releases, install-smoke and upgrade-smoke never set it.
if [[ "${MAX_SKIP_BUNDLE_ENGINE:-}" == 1 ]]; then
    echo "bundle_engine.sh: MAX_SKIP_BUNDLE_ENGINE=1, the engine is not bundled in this build"
    exit 0
fi

root="$(cd "$(dirname "$0")/../.." && pwd)"
# Check before downloads so a partial version bump cannot build a broken app.
engine_version="$(/usr/bin/awk -F '"' '/^version = "/ { print $2; exit }' "$root/engine/pyproject.toml")"
runtime_version="$(/usr/bin/awk -F '"' '/^__version__ = "/ { print $2; exit }' "$root/engine/src/maxd/__init__.py")"
if [[ -z "$engine_version" || "$engine_version" != "${MARKETING_VERSION:?}" || "$engine_version" != "$runtime_version" ]]; then
    echo "error: app version $MARKETING_VERSION, engine version $engine_version and runtime version $runtime_version must match" >&2
    exit 1
fi
python_version="$(cat "$root/engine/.python-version")"
if [[ ! "$python_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "error: engine/.python-version must pin a full Python patch version" >&2
    exit 1
fi
# The merge queue passes this in check builds, which never run the bundled engine.
# Every other build, including release and the smoke scripts, leaves it unset and bundles.
if [[ "${MAX_SKIP_BUNDLE_ENGINE:-}" == 1 ]]; then
    echo "note: MAX_SKIP_BUNDLE_ENGINE=1, not bundling the engine (version check passed)"
    exit 0
fi
resources="${TARGET_BUILD_DIR:?}/${UNLOCALIZED_RESOURCES_FOLDER_PATH:?}"
helpers="${TARGET_BUILD_DIR}/${CONTENTS_FOLDER_PATH:?}/Helpers"
cache="${DERIVED_FILE_DIR:?}/max-engine-tools"
uv_version=0.11.17
mkdir -p "$resources" "$helpers" "$cache"

fetch_uv() {
    local target="$1" digest="$2" archive="$cache/uv-$uv_version-$1.tar.gz"
    if ! check_hash "$digest" "$archive"; then
        rm -f "$archive.part"
        /usr/bin/curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
            --retry 2 --max-time 120 --output "$archive.part" \
            "https://github.com/astral-sh/uv/releases/download/$uv_version/uv-$target.tar.gz"
        check_hash "$digest" "$archive.part" || {
            echo "error: uv $uv_version $target failed checksum verification" >&2
            exit 1
        }
        mv "$archive.part" "$archive"
    fi
    # Extract only the executable after verifying the archive.
    /usr/bin/tar -xOf "$archive" "uv-$target/uv" > "$cache/uv-$target"
    chmod 755 "$cache/uv-$target"
}

check_hash() {
    [[ -f "$2" ]] && printf '%s  %s\n' "$1" "$2" | /usr/bin/shasum -c --status
}

# ARCHS comes from Xcode; a Debug build can request just the active architecture.
slices=()
for arch in ${ARCHS:?}; do
    case "$arch" in
        arm64)
            target=aarch64-apple-darwin
            digest=2a162f6b90ff3691a2f9cae1622e066a3ce592e110f66670cdcc841324b28226
            ;;
        x86_64)
            target=x86_64-apple-darwin
            digest=6c66e41eaf4d15abeda58d3f268161b6e3f742d98390341b174a7cfc1b48841d
            ;;
        *)
            echo "error: no pinned uv binary for $arch" >&2
            exit 1
            ;;
    esac
    fetch_uv "$target" "$digest"
    slices+=("$cache/uv-$target")
done

/usr/bin/lipo -create "${slices[@]}" -output "$helpers/uv"
if [[ "${CODE_SIGNING_ALLOWED:-NO}" == YES && -n "${EXPANDED_CODE_SIGN_IDENTITY:-}" ]]; then
    sign_flags=(--force --options runtime)
    # Developer ID distribution needs a secure timestamp; local builds do not.
    case "${EXPANDED_CODE_SIGN_IDENTITY_NAME:-${CODE_SIGN_IDENTITY:-}}" in
        "Developer ID Application"*) sign_flags+=(--timestamp) ;;
    esac
    /usr/bin/codesign "${sign_flags[@]}" --sign "$EXPANDED_CODE_SIGN_IDENTITY" "$helpers/uv"
fi

source="$resources/engine"
rm -rf "$source"
mkdir -p "$source/src"
# A whitelist keeps .venv, tests, local credentials, and build outputs out of the app.
cp "$root/engine/pyproject.toml" "$root/engine/uv.lock" "$root/engine/.python-version" "$source/"
# Use tracked source only: local Python and environment files are never bundled.
git -C "$root" ls-files -z -- engine/src/maxd | while IFS= read -r -d '' path; do
    from="$root/$path"
    to="$source/${path#engine/}"
    [[ -f "$from" && ! -L "$from" ]] || continue
    mkdir -p "$(dirname "$to")"
    cp "$from" "$to"
done
# The installer compares this id, not the marketing version, so every engine change ships.
build_id="$(/bin/bash "$root/apps/scripts/engine_build_id.sh" "$source")"
printf '%s\n' "$build_id" > "$source/src/maxd/build-id"
mkdir -p "$resources/Licenses"
cp "$root/apps/scripts/uv-LICENSE-MIT" "$resources/Licenses/uv.txt"
