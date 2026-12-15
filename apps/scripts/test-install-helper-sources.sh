#!/bin/sh
# Checks that compile_install_helper in install-smoke-lib.sh passes swiftc
# every MaxKit Agent file whose top-level names the listed files use. The
# helper is compiled from a fixed file list, not the MaxKit package, so a
# listed file that starts calling into a new file breaks the install and
# upgrade smokes on the Mac only. Found in the review of task 435:
# EngineInstallMarker.swift began calling engineInstallPhase while
# EngineInstallPhase.swift was missing from the list. Runs no Swift and no Mac.
# Usage: apps/scripts/test-install-helper-sources.sh
set -eu

scripts_dir=$(cd "$(dirname "$0")" && pwd)
python3 -I - "$scripts_dir/install-smoke-lib.sh" "$scripts_dir/../MaxKit/Sources/MaxKit/Agent" <<'PY'
import pathlib
import re
import sys

lib, agent = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
text = lib.read_text()
body = text[text.index("compile_install_helper()"):]
body = body[: body.index("-o ")]
listed = {agent / name for name in re.findall(r'"\$kit/([A-Za-z]+\.swift)"', body)}
missing_files = sorted(p.name for p in listed if not p.exists())
if missing_files:
    sys.exit(f"FAIL listed files do not exist: {missing_files}")

declaration = re.compile(
    r"^(?:(?:public|internal|nonisolated|final)\s+)*"
    r"(?:struct|enum|class|actor|protocol|typealias|func|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.MULTILINE,
)


def names(path):
    return set(declaration.findall(path.read_text()))


def code(path):
    return "\n".join(line.split("//", 1)[0] for line in path.read_text().splitlines())


declared = set().union(*(names(p) for p in listed))
failures = []
for other in sorted(agent.glob("*.swift")):
    if other in listed:
        continue
    for name in sorted(names(other) - declared):
        users = [p.name for p in sorted(listed) if re.search(rf"\b{name}\b", code(p))]
        if users:
            failures.append(f"{name} from {other.name} is used by {', '.join(users)}")
if failures:
    print("FAIL compile_install_helper is missing sources:")
    for failure in failures:
        print("  " + failure)
    sys.exit(1)
print(f"ok   compile_install_helper lists every source its {len(listed)} files use")
PY
