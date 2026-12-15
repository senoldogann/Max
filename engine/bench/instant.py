"""Measure instant commands against the CLI path (task 691).

POST message -> the ``open`` tool step is done, on a running maxd on
the Mac. The same phrase runs twice per sample: once with
``source=composer`` (the instant path, no model) and once with
``source=intent`` (never admitted, so the Claude CLI path), each in
its own conversation. The budget is p50 <= 300 ms for the instant
path; the CLI numbers are the before/after comparison for the PR.

Run from engine/ on the Mac, with maxd running and a paired device
token in the environment (the token is read, never printed):

    MAX_BENCH_TOKEN=... uv run python bench/instant.py [samples]

``MAX_BENCH_URL`` overrides the default ``http://127.0.0.1:8770`` and
``MAX_BENCH_PHRASE`` the default ``open TextEdit``. The phrase must be
one the instant grammar admits and the desktop gate allows without a
card, or the sample waits for the owner and the numbers lie.
"""

import json
import os
import statistics
import sys
import time
import uuid

import httpx

_BUDGET_MS = 300.0
_TIMEOUT_SECONDS = 120.0


def _sample(client: httpx.Client, phrase: str, source: str) -> float:
    """One POST -> open-step-done measurement, in milliseconds."""
    conversation = client.post("/v1/conversations", json={}).raise_for_status().json()
    started = time.perf_counter()
    sent = (
        client.post(
            f"/v1/conversations/{conversation['id']}/messages",
            json={"text": phrase, "message_id": str(uuid.uuid4()), "source": source},
        )
        .raise_for_status()
        .json()
    )
    run_id = sent.get("run_id")
    if not run_id:
        raise RuntimeError(f"message POST returned no run_id: {sorted(sent)}")
    deadline = started + _TIMEOUT_SECONDS
    with client.stream("GET", f"/v1/runs/{run_id}/events") as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if time.perf_counter() > deadline:
                break
            if not line.startswith("data:"):
                continue
            data = json.loads(line.removeprefix("data:").strip())
            if data.get("type") == "tool_step" and data.get("tool") == "desktop_act":
                return (time.perf_counter() - started) * 1000
            if data.get("type") in ("done", "error"):
                raise RuntimeError(f"run ended before an open step: {data.get('type')}")
    raise RuntimeError("timed out waiting for the open step")


def main() -> int:
    token = os.environ.get("MAX_BENCH_TOKEN", "")
    if not token:
        print("MAX_BENCH_TOKEN is not set; pair a device and pass its token.")
        return 2
    samples = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    phrase = os.environ.get("MAX_BENCH_PHRASE", "open TextEdit")
    base = os.environ.get("MAX_BENCH_URL", "http://127.0.0.1:8770")
    results: dict[str, list[float]] = {"composer": [], "intent": []}
    with httpx.Client(
        base_url=base,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
        trust_env=False,
    ) as client:
        for source in results:
            _sample(client, phrase, source)  # warm-up, unmeasured
            for _ in range(samples):
                results[source].append(_sample(client, phrase, source))
    for source, label in (("composer", "instant"), ("intent", "cli")):
        values = results[source]
        print(
            f"{label}: n={len(values)} p50={statistics.median(values):.0f} ms "
            f"min={min(values):.0f} ms max={max(values):.0f} ms"
        )
    p50 = statistics.median(results["composer"])
    print(f"budget p50 <= {_BUDGET_MS:.0f} ms: {'PASS' if p50 <= _BUDGET_MS else 'FAIL'}")
    return 0 if p50 <= _BUDGET_MS else 1


if __name__ == "__main__":
    raise SystemExit(main())
