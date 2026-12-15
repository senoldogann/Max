#!/bin/bash
# Build an instrumented fixture; never start the packaged MaxAgent or maxd.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
include=()
if [[ "$(uname -s)" != Darwin ]]; then
    # The fixture stubs this Darwin function on Linux. On the Mac the
    # real SDK header also checks the production call's declaration.
    mkdir -p "$scratch/include/mach-o"
    printf '%s\n' '#include <stdint.h>' >"$scratch/include/mach-o/dyld.h"
    include=(-I "$scratch/include")
fi
"${CC:-cc}" -std=c17 -D_POSIX_C_SOURCE=200809L -D_DARWIN_C_SOURCE \
    -Wall -Wextra -Werror ${include[@]+"${include[@]}"} \
    "$root/apps/scripts/tests/max_agent_signals.c" -o "$scratch/launcher-signals"

cases=("$@")
if [[ "$#" == 0 ]]; then
    cases=(startup reap errno inherited signal)
fi
result=0
for test_case in "${cases[@]}"; do
    case "$test_case" in
        startup|reap|errno|inherited|signal) ;;
        *) echo "error: unknown launcher fixture: $test_case" >&2; exit 2 ;;
    esac
    home="$scratch/$test_case"
    engine="$home/Library/Application Support/Max/engine/.venv/bin/maxd"
    mkdir -p "$(dirname "$engine")"
    touch "$engine"
    chmod +x "$engine"
    status=0
    expected=0
    "$scratch/launcher-signals" "$test_case" "$home" || status=$?
    if [[ "$test_case" == signal ]]; then
        expected=$((128 + $(kill -l TERM)))
    fi
    if [[ "$status" == "$expected" ]]; then
        echo "PASS: $test_case"
    else
        echo "FAIL: $test_case (expected $expected, got $status)" >&2
        if [[ -f "$home/Library/Logs/Max/agent.log" ]]; then
            cat "$home/Library/Logs/Max/agent.log" >&2
        fi
        result=1
    fi
done
exit "$result"
