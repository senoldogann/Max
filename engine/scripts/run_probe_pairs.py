#!/usr/bin/env python3
"""Run the headless probe against the baseline and HEAD engines.

The four pairings of the two app builds (MaxKit at the baseline tag
and at HEAD, each through the MaxProbe executable) and the two
engines (the baseline tag's and HEAD's), on one machine: each engine
boots once with the scripted provider, is seeded with one Ask Risky
conversation, and both probes run one scripted session against it
(version check, list, open, send, stream a reply, answer an
approval, read the policy). The cross pairings run first in each
engine: the old app against the new engine is the owner's common
pairing, then the new app against the old engine.

Same API version on both sides: the session must pass. Different
versions: the probe must report update-needed naming the side the
versions say to update, in its verdict and in the sentence the app
shows, and a raw request carrying the app's API version must answer
426 with code api_version_mismatch, the engine's own api_version,
and a sentence naming that same side. The expected side is derived
from the two API versions the workflow read from the contract
machinery, never from the verdict, so a planted wrong side in
either message turns the job red. Nothing imports maxd; the token
is read from the engine's data directory, passed to the probe by
file path, and never printed. Every engine runs on the given
scratch port pair with a fresh data directory under the work
directory and no inherited MAX_* variable; the run refuses to start
on the owner's ports (8770/8771), inside the owner's data directory,
or on a port something already serves (probe_scratch.py).
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from probe_scratch import engine_env, listening_ports, scratch_violations

type Json = bool | int | float | str | list[Json] | dict[str, Json] | None
type JsonObject = dict[str, Json]

PROBE_TIMEOUT_SECONDS = 120.0
HEALTH_TIMEOUT_SECONDS = 60.0
EXPECTED_STEPS = ["version", "list", "open", "send", "stream", "approval", "policy"]
# The words that name each side, in the app's update-needed sentence
# (MaxKit's updateNeededMessage) and in the engine's 426 sentence.
APP_SENTENCE = "Update this app"
MAC_SENTENCE = "Update Max on the Mac"
ENGINE_APP_SENTENCE = "This app is too old"
ENGINE_MAC_SENTENCE = "Max on your Mac is older"


@dataclass(frozen=True)
class Side:
    """One build in a pairing: its label, API version and paths."""

    label: str
    api_version: int
    probe: Path
    engine_dir: Path


def expected_side(app_api: int, engine_api: int) -> str | None:
    """The side a pairing asks to update, or None when versions agree.

    A newer engine than the app means the app updates; a newer app
    than the engine means Max on the Mac updates.
    """
    if engine_api > app_api:
        return "app"
    if app_api > engine_api:
        return "mac"
    return None


def _text(verdict: JsonObject, key: str) -> str | None:
    value = verdict.get(key)
    return value if isinstance(value, str) else None


def _integer(verdict: JsonObject, key: str) -> int | None:
    value = verdict.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def check_verdict(verdict: JsonObject, app_api: int, engine_api: int) -> list[str]:
    """Every way one probe verdict breaks its pairing's expectation."""
    errors: list[str] = []
    if _integer(verdict, "app_api") != app_api:
        errors.append(f"probe reports app_api {verdict.get('app_api')!r}, expected {app_api}")
    if _integer(verdict, "engine_api") != engine_api:
        errors.append(
            f"probe reports engine_api {verdict.get('engine_api')!r}, expected {engine_api}"
        )
    side = expected_side(app_api, engine_api)
    if side is None:
        if verdict.get("verdict") != "ok":
            errors.append(f"same API version but verdict is {verdict.get('verdict')!r}")
            return errors
        if verdict.get("steps") != EXPECTED_STEPS:
            errors.append(f"steps are {verdict.get('steps')!r}, expected {EXPECTED_STEPS!r}")
        if not _text(verdict, "reply"):
            errors.append("the streamed reply is empty")
        if verdict.get("approval") != "allowed":
            errors.append(f"approval is {verdict.get('approval')!r}, expected 'allowed'")
        categories = _integer(verdict, "policy_categories")
        if categories is None or categories < 1:
            errors.append(f"policy_categories is {verdict.get('policy_categories')!r}")
        return errors
    if verdict.get("verdict") != "update-needed":
        errors.append(
            f"API {app_api} app against API {engine_api} engine but verdict is "
            f"{verdict.get('verdict')!r}, expected 'update-needed'"
        )
        return errors
    if verdict.get("side") != side:
        errors.append(f"verdict names side {verdict.get('side')!r}, expected {side!r}")
    message = _text(verdict, "message") or ""
    wanted, unwanted = (
        (APP_SENTENCE, MAC_SENTENCE) if side == "app" else (MAC_SENTENCE, APP_SENTENCE)
    )
    if wanted not in message or unwanted in message:
        errors.append(f"app sentence {message!r} does not name the {side} side")
    return errors


def check_raw(status: int, body: Json, app_api: int, engine_api: int) -> list[str]:
    """Every way the raw answer to the app's API version breaks expectation.

    The probe reads the app's behaviour; this reads the engine's own
    426, which the app never shows verbatim.
    """
    side = expected_side(app_api, engine_api)
    if side is None:
        if status != 200:
            return [f"same API version but the raw request answered {status}"]
        return []
    errors: list[str] = []
    if status != 426:
        return [f"API {app_api} request against API {engine_api} engine answered {status}, not 426"]
    detail = body.get("detail") if isinstance(body, dict) else None
    if not isinstance(detail, dict):
        return [f"the 426 body carries no detail object: {body!r}"]
    if detail.get("code") != "api_version_mismatch":
        errors.append(f"the 426 code is {detail.get('code')!r}, not 'api_version_mismatch'")
    if detail.get("api_version") != engine_api:
        errors.append(
            f"the 426 api_version is {detail.get('api_version')!r}, expected {engine_api}"
        )
    sentence = detail.get("error")
    sentence = sentence if isinstance(sentence, str) else ""
    wanted, unwanted = (
        (ENGINE_APP_SENTENCE, ENGINE_MAC_SENTENCE)
        if side == "app"
        else (ENGINE_MAC_SENTENCE, ENGINE_APP_SENTENCE)
    )
    if wanted not in sentence or unwanted in sentence:
        errors.append(f"engine sentence {sentence!r} does not name the {side} side")
    return errors


def provider_script() -> JsonObject:
    """The scripted turns one engine serves: two probe sessions, each
    a text reply then an approval. A mismatched probe stops at the
    version check and consumes none, which is fine."""
    turns: list[Json] = []
    for _ in range(2):
        turns.append([{"type": "text", "text": "Probe reply."}])
        turns.append(
            [
                {
                    "type": "approval",
                    "label": "Send reply",
                    "allowed_text": "Probe approval was allowed.",
                    "denied_text": "Probe approval was denied.",
                }
            ]
        )
    return {"turns": turns}


def http(
    method: str, url: str, token: str, api_version: int, body: JsonObject | None
) -> tuple[int, Json]:
    """One request as the local device at one API version; HTTP
    errors return their status and body instead of raising, because
    the 426 is an expected answer here."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("X-Max-API", str(api_version))
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=30.0) as response:
            raw: bytes = response.read()
            status: int = response.status
    except urllib.error.HTTPError as error:
        raw = error.read()
        status = error.code
    try:
        parsed = cast(Json, json.loads(raw.decode()))
    except ValueError:
        parsed = None
    return status, parsed


class Engine:
    """One booted engine and the seeded conversation both probes open."""

    def __init__(self, side: Side, work: Path, port: int, tailnet_port: int) -> None:
        self.side = side
        self.work = work
        self.port = port
        self.base_url = f"http://127.0.0.1:{port}"
        self.token_file = work / "data" / "local-device-token"
        script = work / "script.json"
        script.write_text(json.dumps(provider_script()))
        env = engine_env(os.environ, work, port, tailnet_port, script)
        busy = listening_ports([port, tailnet_port])
        if busy:
            raise RuntimeError(
                f"port(s) {busy} already accept connections; the probe boots its own engine "
                "and never talks to one it did not start, so pick free ports"
            )
        log = (work / "daemon.log").open("ab")
        self.process = subprocess.Popen(
            ["uv", "run", "--project", str(side.engine_dir), "maxd"],
            env=env,
            stdout=log,
            stderr=log,
        )

    def token(self) -> str:
        return self.token_file.read_text().strip()

    def wait_ready(self) -> None:
        deadline = time.monotonic() + HEALTH_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(
                    f"{self.side.label} engine exited with {self.process.returncode} "
                    f"before answering health; log tail:\n{self.log_tail()}"
                )
            try:
                status, _ = http("GET", f"{self.base_url}/v1/health", "", 0, None)
            except OSError:
                status = 0
            if status == 200 and self.token_file.exists() and self.token():
                return
            time.sleep(0.2)
        raise RuntimeError(f"{self.side.label} engine did not answer /v1/health in time")

    def log_tail(self) -> str:
        log = self.work / "daemon.log"
        if not log.exists():
            return "(no log)"
        lines = log.read_text(errors="replace").splitlines()[-40:]
        tail = "\n".join(lines)
        if self.token_file.exists():
            tail = tail.replace(self.token(), "(token)")
        return tail

    def seed(self) -> None:
        """One Ask Risky conversation, so the approval run really asks
        instead of Full Auto deciding it. Seeded at the engine's own
        API version, whichever probe is about to run."""
        status, body = http(
            "POST",
            f"{self.base_url}/v1/conversations",
            self.token(),
            self.side.api_version,
            {"title": "Probe"},
        )
        conversation_id = body.get("id") if isinstance(body, dict) else None
        if status not in (200, 201) or not isinstance(conversation_id, str):
            raise RuntimeError(f"seeding the conversation answered {status}: {body!r}")
        status, body = http(
            "PATCH",
            f"{self.base_url}/v1/conversations/{conversation_id}",
            self.token(),
            self.side.api_version,
            {"approval_mode": "ask_risky"},
        )
        if status != 200:
            raise RuntimeError(f"setting Ask Risky answered {status}: {body!r}")

    def stop(self) -> None:
        self.process.terminate()
        try:
            self.process.wait(timeout=10.0)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=10.0)


def run_probe(app: Side, engine: Engine) -> JsonObject:
    completed = subprocess.run(
        [str(app.probe), "--base-url", engine.base_url, "--token-file", str(engine.token_file)],
        capture_output=True,
        text=True,
        timeout=PROBE_TIMEOUT_SECONDS,
        check=False,
    )
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    if len(lines) != 1:
        raise RuntimeError(
            f"the {app.label} probe printed {len(lines)} lines, expected one verdict line; "
            f"stderr: {completed.stderr.strip()[-500:]}"
        )
    try:
        verdict = cast(Json, json.loads(lines[0]))
    except ValueError as error:
        raise RuntimeError(f"the {app.label} probe verdict is not JSON: {lines[0]!r}") from error
    if not isinstance(verdict, dict):
        raise RuntimeError(f"the {app.label} probe verdict is not an object: {lines[0]!r}")
    if completed.returncode != 0 and verdict.get("verdict") != "error":
        raise RuntimeError(
            f"the {app.label} probe exited {completed.returncode} with verdict {verdict!r}"
        )
    return verdict


def run_engine(engine_side: Side, apps: list[Side], work: Path, port: int) -> list[str]:
    """Both probes against one engine; returns every failure line."""
    failures: list[str] = []
    engine = Engine(engine_side, work, port, port + 1)
    try:
        engine.wait_ready()
        engine.seed()
        for app in apps:
            pair = (
                f"{app.label} app (API {app.api_version}) x "
                f"{engine_side.label} engine (API {engine_side.api_version})"
            )
            try:
                verdict = run_probe(app, engine)
                errors = check_verdict(verdict, app.api_version, engine_side.api_version)
                status, body = http(
                    "GET",
                    f"{engine.base_url}/v1/conversations",
                    engine.token(),
                    app.api_version,
                    None,
                )
                errors += check_raw(status, body, app.api_version, engine_side.api_version)
            except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
                errors = [str(error)]
            if errors:
                failures += [f"{pair}: {error}" for error in errors]
                print(f"FAIL {pair}")
                for error in errors:
                    print(f"  {error}")
            else:
                print(f"PASS {pair}")
    finally:
        engine.stop()
    return failures


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-api", type=int, required=True)
    parser.add_argument("--head-api", type=int, required=True)
    parser.add_argument("--baseline-probe", type=Path, required=True)
    parser.add_argument("--head-probe", type=Path, required=True)
    parser.add_argument("--baseline-engine-dir", type=Path, required=True)
    parser.add_argument("--head-engine-dir", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args(argv)
    problems = scratch_violations(args.work_dir, args.port, args.port + 1, Path.home())
    if problems:
        raise SystemExit("refusing to start, not a scratch setup: " + "; ".join(problems))
    baseline = Side("baseline", args.baseline_api, args.baseline_probe, args.baseline_engine_dir)
    head = Side("head", args.head_api, args.head_probe, args.head_engine_dir)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    # Cross pairings first in each engine, then the same-side pairing.
    for engine_side, apps in ((head, [baseline, head]), (baseline, [head, baseline])):
        work = Path(tempfile.mkdtemp(prefix=f"{engine_side.label}-", dir=args.work_dir))
        failures += run_engine(engine_side, apps, work, args.port)
    if failures:
        print(f"{len(failures)} probe pairing failure(s)")
        return 1
    print("all four probe pairings passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
