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

real_startup() {
    local shared_flags=()
    local libraries=()
    local library
    if [[ "$(uname -s)" == Darwin ]]; then
        shared_flags=(-dynamiclib)
        library="$scratch/startup-timing.dylib"
    else
        shared_flags=(-shared -fPIC)
        libraries=(-ldl)
        library="$scratch/startup-timing.so"
        printf '%s\n' '#include <stdint.h>' 'int _NSGetExecutablePath(char *, uint32_t *);' \
            >"$scratch/include/mach-o/dyld.h"
    fi
    local fixtures="$root/apps/scripts/tests"
    local flags=(-std=c17 -D_POSIX_C_SOURCE=200809L -D_DARWIN_C_SOURCE -Wall -Wextra -Werror)
    "${CC:-cc}" "${flags[@]}" "${shared_flags[@]}" "$fixtures/max_agent_test_timing.c" ${libraries[@]+"${libraries[@]}"} -o "$library"
    "${CC:-cc}" "${flags[@]}" "$fixtures/max_agent_fake_maxd.c" -o "$scratch/fake-maxd"
    "${CC:-cc}" "${flags[@]}" ${include[@]+"${include[@]}"} -Dgetpwuid=fixture_getpwuid \
        "$root/apps/agent/max_agent.c" "$fixtures/max_agent_test_account.c" -o "$scratch/scratch-launcher"
    nm -u "$scratch/scratch-launcher" >"$scratch/undefined-symbols"
    if grep -Eq '(^|[[:space:]])_?getpwuid([$@].*)?([[:space:]]|$)' "$scratch/undefined-symbols"; then
        echo "error: refusing to run a launcher that still imports getpwuid" >&2
        return 2
    fi
    python3 -I "$fixtures/max_agent_startup.py" "$scratch"
}

if [[ "$#" == 1 && "$1" == integration ]]; then
    real_startup
    exit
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
if [[ "$result" == 0 && "$#" == 0 ]]; then
    real_startup
fi
exit "$result"
