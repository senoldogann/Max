"""Booting and seeding the engine the fixtures are captured from."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upgrade_client import ApiError, http_json
from upgrade_data import provider_script
from upgrade_ideas import ideas_turn

SCRIPTS = Path(__file__).resolve().parent


def engine_env(work: Path, port: int, tailnet: int, script: Path | None) -> dict[str, str]:
    env = {
        **os.environ,
        "TZ": "UTC",
        "MAX_DATA_DIR": str(work / "data"),
        "MAX_LOG_DIR": str(work / "logs"),
        "MAX_PORT": str(port),
        "MAX_TAILNET_PORT": str(tailnet),
        "MAX_TEST_MODE": "1",
    }
    if script is not None:
        env["MAX_PROVIDER"] = "scripted"
        env["MAX_SCRIPTED_PROVIDER_FILE"] = str(script)
    else:
        env.pop("MAX_PROVIDER", None)
        env["MAX_CLAUDE_PATH"] = "/usr/bin/true"
    return env


def start_engine(
    engine_dir: Path, work: Path, port: int, tailnet: int, script: Path | None
) -> subprocess.Popen[bytes]:
    # The interpreter running the capture is the captured checkout's
    # engine environment (the workflow selects it with uv run --project),
    # so maxd starts from it rather than from a second uv resolve.
    log = (work / "daemon.log").open("ab")
    return subprocess.Popen(
        [sys.executable, "-c", "from maxd.main import main; main()"],
        cwd=engine_dir,
        env=engine_env(work, port, tailnet, script),
        stdout=log,
        stderr=log,
    )


def wait_health(port: int, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise ApiError(f"maxd exited with {process.returncode} before answering health")
        try:
            http_json("GET", f"http://127.0.0.1:{port}/v1/health", None, {})
            return
        except Exception:
            time.sleep(0.2)
    raise ApiError("maxd did not answer /v1/health in time")


def seed_engine(work: Path, port: int, expect_api: int, command: str) -> None:
    args = [
        sys.executable,
        str(SCRIPTS / "seed_upgrade_data.py"),
        command,
        "--base-url",
        f"http://127.0.0.1:{port}",
        "--token-file",
        str(work / "data" / "local-device-token"),
        "--manifest",
        str(work / "manifest.json"),
        "--expect-api",
        str(expect_api),
    ]
    if command == "seed":
        args += [
            "--paired-token-file",
            str(work / "paired-token"),
            "--data-dir",
            str(work / "data"),
        ]
    subprocess.run(args, check=True)


def capture_provider_script(work: Path) -> Path:
    script = provider_script("old")
    turns = script["turns"]
    assert isinstance(turns, list)
    # The seed consumes its turns in order; the capture's own runs
    # follow: two chat replies, one approval, the ideas refresh's
    # answer, one stoppable reply.
    turns += [
        [{"type": "text", "text": "Fixture reply."}],
        [{"type": "text", "text": "Fixture queued reply."}],
        [
            {
                "type": "approval",
                "label": "Send reply",
                "allowed_text": "Fixture approval allowed.",
                "denied_text": "Fixture approval denied.",
            }
        ],
        ideas_turn(),
        [
            {"type": "text", "text": "Fixture reply before the stop."},
            {"type": "wait", "milliseconds": 30000},
        ],
        # Only plain replies after the stop: optional routes must never
        # consume the approval or ideas turn when a feature is present.
        [{"type": "text", "text": "Fixture revision reply."}],
        [{"type": "text", "text": "Fixture edited reply."}],
        [{"type": "text", "text": "Fixture regenerated reply."}],
        [{"type": "text", "text": "Fixture located reply."}],
        [{"type": "text", "text": "Fixture feed reply."}],
    ]
    path = work / "script.json"
    path.write_text(json.dumps(script))
    return path
