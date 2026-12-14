"""The scratch boundary of the probe pairings.

The pairings boot real engines, so they must never reach the
owner's engine (127.0.0.1:8770 and its tailnet listener on 8771) or
the owner's data directory (~/Library/Application Support/Max).
Every engine here runs on a port picked by the caller with a fresh
data and log directory under the work directory; this module checks
that boundary before anything starts and builds the engine's
environment from scratch values only. Standard library only.
"""

import socket
from collections.abc import Mapping
from pathlib import Path

OWNER_PORTS = frozenset({8770, 8771})
OWNER_DATA_SUBPATH = Path("Library") / "Application Support" / "Max"
ENV_PREFIX = "MAX_"


def scratch_violations(work_dir: Path, port: int, tailnet_port: int, home: Path) -> list[str]:
    """Every way a work directory and port pair could touch the owner's engine.

    Both directories are compared resolved, so a symlink into the
    owner's data directory is caught as well.
    """
    problems: list[str] = []
    for name, value in (("port", port), ("tailnet port", tailnet_port)):
        if value in OWNER_PORTS:
            problems.append(f"the {name} {value} belongs to the owner's engine")
        if not 1024 <= value <= 65535:
            problems.append(f"the {name} {value} is outside 1024-65535")
    owner_data = (home / OWNER_DATA_SUBPATH).resolve()
    resolved = work_dir.resolve()
    if resolved == owner_data or owner_data in resolved.parents:
        problems.append(f"the work directory {resolved} is inside the owner's data {owner_data}")
    if resolved in owner_data.parents:
        problems.append(f"the work directory {resolved} contains the owner's data {owner_data}")
    return problems


def engine_env(
    inherited: Mapping[str, str],
    work: Path,
    port: int,
    tailnet_port: int,
    script: Path,
) -> dict[str, str]:
    """The environment of one scratch engine.

    Every inherited MAX_* variable is dropped, so a data directory,
    port, provider or key exported in the caller's shell cannot leak
    in; the scratch values are the only ones the engine sees.
    """
    kept = {key: value for key, value in inherited.items() if not key.startswith(ENV_PREFIX)}
    return {
        **kept,
        "TZ": "UTC",
        "MAX_DATA_DIR": str(work / "data"),
        "MAX_LOG_DIR": str(work / "logs"),
        "MAX_PORT": str(port),
        "MAX_TAILNET_PORT": str(tailnet_port),
        "MAX_TEST_MODE": "1",
        "MAX_PROVIDER": "scripted",
        "MAX_SCRIPTED_PROVIDER_FILE": str(script),
    }


def listening_ports(ports: list[int]) -> list[int]:
    """The ports that already accept a connection on 127.0.0.1.

    A probe must only ever talk to the engine it booted, so a port
    that is already served (the owner's engine, a leftover process)
    stops the run before anything starts.
    """
    busy: list[int] = []
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1.0)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                busy.append(port)
    return busy
