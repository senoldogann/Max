#!/usr/bin/env python3
"""Capture decode fixtures from a seeded engine.

Boots maxd from one checkout, seeds it with the upgrade seed
script, calls every route in ``decode_fixture_table.ROUTES`` and
writes the raw JSON answers with a manifest. Values the seed does
not produce are synthesised and marked (``decode_fixture_synth``).
The schedule routes run after a restart under the real provider
name, which a scripted engine refuses to store schedules without;
the upgrade smoke seeds the same way. The regular capture imports
maxd only to plant a card picture where the engine lists
``card_media`` (``decode_fixture_card_picture``), besides the head's
explicit Skills harness capture, so the regular path still works
against the baseline tag's engine. Run it from the checkout being
captured, whose scripts sit beside this file.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from decode_fixture_engine import (
    capture_provider_script,
    seed_engine,
    start_engine,
    wait_health,
)
from decode_fixture_items import item_fixtures
from decode_fixture_routes import Capture, capture_schedules, capture_scripted
from decode_fixture_schema import omitted_baseline_gets
from decode_fixture_synth import enum_fixtures, error_fixtures, event_fixtures
from decode_fixture_table import ROUTES
from upgrade_client import ApiError, connect
from upgrade_json import JsonObject, as_object, parse


def capture(
    engine_dir: Path,
    out: Path,
    expect_api: int,
    port: int,
    tailnet: int,
    *,
    skills: bool = False,
    reference_openapi: Path | None = None,
) -> None:
    work = out.with_name(out.name + "-work")
    (work / "data").mkdir(parents=True)
    (work / "logs").mkdir(parents=True)
    (work / "data" / "settings.json").write_text(
        '{"version": 1, "opencode_go_model": "seed-model"}\n'
    )
    openapi = as_object(parse((engine_dir / "openapi.json").read_text()))
    reference = as_object(parse(reference_openapi.read_text())) if reference_openapi else None
    omitted = omitted_baseline_gets(openapi, ROUTES) if reference is not None else {}
    for path in sorted(set(omitted.values())):
        print(f"omitted baseline GET {path}: not in the tagged OpenAPI")
    capture_state = Capture(out, omitted_gets=frozenset(omitted))
    process = start_engine(engine_dir, work, port, tailnet, capture_provider_script(work))
    try:
        wait_health(port, process)
        seed_engine(work, port, expect_api, "seed")
        token = (work / "data" / "local-device-token").read_text().strip()
        client = connect(f"http://127.0.0.1:{port}", token, expect_api)
        capture_scripted(client, capture_state, work / "data")
    finally:
        process.terminate()
        process.wait(timeout=30)
    process = start_engine(engine_dir, work, port, tailnet, None)
    try:
        wait_health(port, process)
        seed_engine(work, port, expect_api, "seed-schedules")
        token = (work / "data" / "local-device-token").read_text().strip()
        client = connect(f"http://127.0.0.1:{port}", token, expect_api)
        capture_schedules(client, capture_state)
    finally:
        process.terminate()
        process.wait(timeout=30)
    if skills:
        from decode_fixture_skills import capture_skills

        capture_skills(work / "skills-fixture", capture_state)
    _finish(capture_state, openapi, expect_api, skills=skills, reference_openapi=reference)


def _finish(
    capture_state: Capture,
    openapi: JsonObject,
    expect_api: int,
    *,
    skills: bool,
    reference_openapi: JsonObject | None,
) -> None:
    missing = [
        route.name
        for route in ROUTES
        if route.name not in capture_state.bodies
        and route.name not in capture_state.omitted_gets
        and (skills or not route.pilot_only)
    ]
    if missing:
        raise ApiError(f"routes with no fixture: {', '.join(missing)}")
    types = {route.name: route.swift_type for route in ROUTES}
    entries, coverage = enum_fixtures(
        capture_state.bodies,
        types,
        openapi,
        capture_state.out,
        reference_openapi=reference_openapi,
        omitted_gets=capture_state.omitted_gets,
    )
    event_entries, event_coverage = event_fixtures(capture_state.out)
    errors = error_fixtures(capture_state.out)
    items = item_fixtures(capture_state.bodies, types["messages"], openapi, capture_state.out)
    all_entries = capture_state.entries + entries + event_entries + errors + items
    manifest = {
        "api_version": expect_api,
        "entries": all_entries,
        "enum_coverage": coverage | event_coverage,
    }
    (capture_state.out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    )
    print(f"captured {len(all_entries)} fixtures in {capture_state.out}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-dir", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--expect-api", required=True, type=int)
    parser.add_argument("--port", type=int, default=18770)
    parser.add_argument("--tailnet-port", type=int, default=18771)
    parser.add_argument("--capture-skills-test-harness", action="store_true")
    parser.add_argument("--reference-openapi", type=Path, help="Head schema for a baseline capture")
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        capture(
            Path(args.engine_dir),
            out,
            args.expect_api,
            args.port,
            args.tailnet_port,
            skills=args.capture_skills_test_harness,
            reference_openapi=args.reference_openapi,
        )
    except (ApiError, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
