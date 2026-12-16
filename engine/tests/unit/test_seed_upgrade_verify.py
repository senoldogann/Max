"""Unit tests: the upgrade seed's thin adapters, seed and verify (task 410).

The live seed/verify cycle runs in apps/scripts/upgrade-smoke.sh on a
Mac; here the engine, the client and the data directory are stand-ins.
Task 410 came from the fifth independent re-check of the upgrade smoke.
"""

import argparse
import importlib.util
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest


def _load(name: str) -> ModuleType:
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location(name, scripts / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


seed_upgrade_data = _load("seed_upgrade_data")
upgrade_data = sys.modules["upgrade_data"]
ApiError = sys.modules["upgrade_client"].ApiError
Check = sys.modules["upgrade_checks"].Check

# The scripts are on sys.path after _load, and basedpyright's extraPaths
# names them, so the helpers below type against the real Manifest.
from upgrade_checks import expected_manifest, run_history_checks  # noqa: E402
from upgrade_json import JsonObject  # noqa: E402
from upgrade_manifest import Conversation, Manifest, Policy  # noqa: E402
from upgrade_runs import STARTED_RUN_BACKFILL, empty_history  # noqa: E402

_ROW = {"id": "00000000-0000-4000-8000-000000000364", "platform": "macos", "status": "open"}


def _answer(value: object) -> Callable[..., object]:
    """A stand-in for any adapter step: ignores its arguments, returns ``value``."""

    def stub(*args: object) -> object:
        return value

    return stub


def _manifest() -> Manifest:
    return Manifest(
        engine_version={"api_version": 3, "engine_build": "seed-build"},
        conversations=[],
        approvals=[],
        policy=Policy(revision=1, choices=dict(upgrade_data.POLICY_CHOICES)),
        goals=[],
        ideas=[],
        schedules=[{"id": "s1", "enabled": True}, {"id": "s2", "enabled": False}],
        devices=[],
        settings_file=dict(seed_upgrade_data.SEEDED_SETTINGS),
        settings_problem=None,
        memory_sha256={},
        report_body={"id": _ROW["id"]},
        report_row=dict(_ROW),
        report_screenshot_sha256="e" * 64,
        run_history=empty_history(),
        skips=[],
    )


def _stub_engine(monkeypatch: pytest.MonkeyPatch, survived: list[bool]) -> None:
    """Every network-facing step of seed and verify, answered in memory."""
    client = SimpleNamespace(api_version=3, version={"engine_build": "seed-build"})
    module = seed_upgrade_data
    monkeypatch.setattr(module, "read_manifest", _answer(_manifest()))
    monkeypatch.setattr(module, "connect_args", _answer(client))
    monkeypatch.setattr(module, "snapshot", _answer(_manifest()))
    monkeypatch.setattr(module, "snapshot_run_history", _answer(empty_history()))
    monkeypatch.setattr(module, "applied_migrations", _answer(frozenset[str]()))
    monkeypatch.setattr(module, "verify_identity", _answer(Check("IDENTITY.md", True, "")))
    monkeypatch.setattr(module, "paired_token_authenticates", _answer(Check("paired", True, "")))

    def report_survived(client: object, before: Manifest) -> object:
        survived.append(True)
        return Check("problem report survived", True, "")

    monkeypatch.setattr(module, "report_survived", report_survived)


def _verify_args(tmp_path: Path) -> argparse.Namespace:
    paired = tmp_path / "paired"
    paired.write_text("token")
    return argparse.Namespace(
        manifest=str(tmp_path / "manifest.json"),
        paired_token_file=str(paired),
        expect_build="seed-build",
        tailnet_port=1,
        data_dir=str(tmp_path),
    )


def test_verify_compares_the_row_when_the_screenshot_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Fifth re-check of the upgrade smoke: with a directory in the
    screenshot's place, verify printed only "state readable" and never
    compared the row, so a closed report went unnamed. Fails before the
    fix: no "status:" line."""
    survived: list[bool] = []
    _stub_engine(monkeypatch, survived)
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        connection.execute("CREATE TABLE problem_reports (id TEXT, platform TEXT, status TEXT)")
        connection.execute(
            "INSERT INTO problem_reports VALUES (?, 'macos', 'closed')", (_ROW["id"],)
        )
    (tmp_path / "reports" / f"{_ROW['id']}.jpg").mkdir(parents=True)
    assert seed_upgrade_data.verify(_verify_args(tmp_path)) == 1
    out = capsys.readouterr().out
    assert "status: 'open' -> 'closed'" in out
    assert "FAIL - problem report state readable" in out and "screenshot" in out
    assert "screenshot sha256" not in out
    assert survived == []


def test_verify_and_seed_fail_on_a_stored_state_read_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Fifth re-check of the upgrade smoke: the strict lines in the thin
    adapters had no test; dropping either one left the suite green."""
    survived: list[bool] = []
    _stub_engine(monkeypatch, survived)
    state = upgrade_data.ReportState(dict(_ROW), "e" * 64, "database is locked", None)
    clean = upgrade_data.ReportState(dict(_ROW), "e" * 64)
    monkeypatch.setattr(seed_upgrade_data, "report_state", _answer(clean))
    assert seed_upgrade_data.verify(_verify_args(tmp_path)) == 0
    assert survived == [True]
    survived.clear()
    monkeypatch.setattr(seed_upgrade_data, "report_state", _answer(state))
    # Row and digest match, so only the appended check can fail verify.
    assert seed_upgrade_data.verify(_verify_args(tmp_path)) == 1
    out = capsys.readouterr().out
    assert "FAIL - problem report state readable (database is locked)" in out
    assert survived == []

    for name in ("seed_conversations", "seed_ideas", "seed_settings"):
        monkeypatch.setattr(seed_upgrade_data, name, _answer(None))
    monkeypatch.setattr(seed_upgrade_data, "pair_device", _answer("token"))
    monkeypatch.setattr(seed_upgrade_data, "file_report", _answer({"id": _ROW["id"]}))
    args = _verify_args(tmp_path)
    with pytest.raises(ApiError, match="database is locked"):
        seed_upgrade_data.seed(args)
    assert not Path(args.manifest).exists()


def test_verify_reads_identity_into_the_manifest_it_compares(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review-423 (blocking): seed records IDENTITY.md's digest with
    ``with_identity`` but verify built its manifest from plain
    ``snapshot``, so once a stable tag serves IDENTITY.md every release
    smoke would fail "identity: abc… -> ". Through verify's own path:
    the seeded manifest holds the digest, the snapshot does not, and
    the engine serves the same digest."""
    digest = "a" * 64
    before = replace(_manifest(), memory_sha256={"soul": "b" * 64, "identity": digest})
    snapshot = replace(_manifest(), memory_sha256={"soul": "b" * 64})

    def get_identity(path: str) -> dict[str, str]:
        assert path == "/v1/memory/identity"
        return {"sha256": digest}

    client = SimpleNamespace(
        api_version=3,
        version={"engine_build": "seed-build", "identity_file": True},
        get=get_identity,
    )
    module = seed_upgrade_data
    monkeypatch.setattr(module, "read_manifest", _answer(before))
    monkeypatch.setattr(module, "connect_args", _answer(client))
    monkeypatch.setattr(module, "snapshot", _answer(snapshot))
    monkeypatch.setattr(module, "snapshot_run_history", _answer(empty_history()))
    monkeypatch.setattr(module, "applied_migrations", _answer(frozenset[str]()))
    monkeypatch.setattr(module, "paired_token_authenticates", _answer(Check("paired", True, "")))
    monkeypatch.setattr(module, "report_survived", _answer(Check("survived", True, "")))
    clean = upgrade_data.ReportState(dict(_ROW), "e" * 64)
    monkeypatch.setattr(module, "report_state", _answer(clean))
    assert seed_upgrade_data.verify(_verify_args(tmp_path)) == 0


def _with_runs(manifest: Manifest, *rows: JsonObject) -> Manifest:
    return replace(manifest, run_history={**empty_history(), "runs": list(rows)})


def test_started_run_backfill_is_expected_only_where_the_store_ran_it() -> None:
    """The 2026-12-16 release upgrade smoke failed on chat_started 0 -> 1.

    Migration m20261216165408 (task 723) marks stored runs that started;
    the verifier read that documented backfill as lost data. A run with
    no sign it started keeps its 0, and a rolled-back store, which never
    ran the migration, must hold the seeded rows exactly.
    """
    done: JsonObject = {"id": "a", "status": "done", "chat_started": 0}
    replied: JsonObject = {"id": "b", "status": "error", "chat_started": 0}
    skipped: JsonObject = {"id": "c", "status": "error", "chat_started": 0}
    reply = Conversation(row={"id": "k"}, messages=[{"role": "assistant", "run_id": "b"}])
    seeded = replace(_with_runs(_manifest(), done, replied, skipped), conversations=[reply])
    upgraded = _with_runs(
        _manifest(), {**done, "chat_started": 1}, {**replied, "chat_started": 1}, skipped
    )
    every = _with_runs(
        _manifest(),
        {**done, "chat_started": 1},
        {**replied, "chat_started": 1},
        {**skipped, "chat_started": 1},
    )
    migrated = expected_manifest(seeded, frozenset({STARTED_RUN_BACKFILL})).run_history
    rolled_back = expected_manifest(seeded, frozenset()).run_history
    assert all(item.ok for item in run_history_checks(migrated, upgraded.run_history))
    assert any(
        not item.ok and "id c: field chat_started" in item.detail
        for item in run_history_checks(migrated, every.run_history)
    )
    assert all(item.ok for item in run_history_checks(rolled_back, seeded.run_history))
    assert not all(item.ok for item in run_history_checks(rolled_back, upgraded.run_history))
