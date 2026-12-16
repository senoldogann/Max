"""Unit tests: IDENTITY.md in the upgrade smoke (review-423); the live
seed/verify cycle runs in apps/scripts/upgrade-smoke.sh on a Mac."""

import hashlib
import importlib.util
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    sys.path.insert(0, str(_SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


upgrade_identity = _load("upgrade_identity")

from upgrade_manifest import Manifest  # noqa: E402
from upgrade_runs import empty_history  # noqa: E402

_TEMPLATE = b"# IDENTITY.md\n\n- **Name:** Max\n"


def _manifest(memory: dict[str, str]) -> Manifest:
    return Manifest(
        engine_version={},
        conversations=[],
        approvals=[],
        policy=sys.modules["upgrade_manifest"].Policy(revision=1, choices={}),
        goals=[],
        ideas=[],
        schedules=[],
        devices=[],
        settings_file={},
        settings_problem=None,
        memory_sha256=memory,
        report_body=None,
        report_row=None,
        report_screenshot_sha256=None,
        run_history=empty_history(),
        skips=[],
    )


def test_an_old_engine_without_identity_needs_the_template_on_the_new_one() -> None:
    """Found by review-423: the upgrade smoke never looked at IDENTITY.md.
    OLD had none, so NEW must serve it holding the shipped template."""
    before = _manifest({"soul": "a", "memory": "b"})
    seeded = replace(
        before,
        memory_sha256={
            "soul": "a",
            "memory": "b",
            "identity": hashlib.sha256(_TEMPLATE).hexdigest(),
        },
    )
    assert upgrade_identity.identity_check(before, seeded, _TEMPLATE).ok
    changed = replace(seeded, memory_sha256={**seeded.memory_sha256, "identity": "0" * 64})
    assert not upgrade_identity.identity_check(before, changed, _TEMPLATE).ok
    missing = upgrade_identity.identity_check(before, before, _TEMPLATE)
    assert not missing.ok and "does not serve IDENTITY.md" in missing.detail


def test_an_old_engine_with_identity_is_compared_with_the_memory_files() -> None:
    """Found by review-423: when OLD serves IDENTITY.md it is seeded and its
    digest rides with the memory files, whose comparison fails on a change."""
    before = _manifest({"soul": "a", "memory": "b", "identity": "c"})
    assert upgrade_identity.identity_check(before, before, _TEMPLATE).ok
    upgrade_checks = sys.modules["upgrade_checks"]
    changed = replace(before, memory_sha256={**before.memory_sha256, "identity": "d"})
    failed = [
        check.name for check in upgrade_checks.manifest_checks(before, changed) if not check.ok
    ]
    assert "memory files unchanged" in failed


def test_the_rollback_leg_verifies_identity_against_the_seeding_engine() -> None:
    """Found by the 2026-12-16 release smoke (OLD d7a237a5c, NEW e74c7bc1d):
    after the planted failed update, OLD serves the restored data again and
    has no IDENTITY.md, yet verify demanded NEW's template there, so the
    smoke failed a rollback that lost nothing. The engine that seeded the
    data now passes when the file is as it left it; a newer engine without
    the file still fails."""
    client_type = sys.modules["upgrade_client"].Client
    old = {"engine_build": "old-build", "engine_version": "0.1.0"}
    before = replace(_manifest({"soul": "a", "memory": "b"}), engine_version=old)
    rolled_back = client_type(base_url="http://127.0.0.1:9", token="t", api_version=3, version=old)
    assert upgrade_identity.verify_identity(rolled_back, before, before).ok
    new = {"engine_build": "new-build", "engine_version": "0.1.0"}
    newer = client_type(base_url="http://127.0.0.1:9", token="t", api_version=3, version=new)
    missing = upgrade_identity.verify_identity(newer, before, before)
    assert not missing.ok and "does not serve IDENTITY.md" in missing.detail
    seeded = replace(before, memory_sha256={**before.memory_sha256, "identity": "c"})
    assert not upgrade_identity.unchanged_identity_check(seeded, before).ok


def test_the_template_the_check_reads_is_the_shipped_one() -> None:
    """Found by review-423: the expected IDENTITY.md is the engine's own
    template, not a copy kept in the script."""
    assert upgrade_identity.TEMPLATE.read_bytes().startswith(b"# IDENTITY.md")
