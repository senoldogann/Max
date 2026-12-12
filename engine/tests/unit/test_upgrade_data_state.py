"""Unit tests: the upgrade seed's stored-state reads (task 364 round 4).

Split from test_seed_upgrade_data.py so each file stays under the line
limit. The live seed/verify cycle runs in apps/scripts/upgrade-smoke.sh
on a Mac; here the data directory and the client are fakes.
"""

import hashlib
import importlib.util
import sqlite3
import sys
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


upgrade_data = _load("upgrade_data")
upgrade_ideas = _load("upgrade_ideas")

# The class the scripts themselves raise, not a second load's.
ApiError = sys.modules["upgrade_client"].ApiError


def _report_db(data_dir: Path, row: bool) -> None:
    with sqlite3.connect(data_dir / "maxd.sqlite3") as connection:
        connection.execute(
            "CREATE TABLE problem_reports (id TEXT, platform TEXT, body_json TEXT,"
            " has_screenshot INTEGER, closed_at TEXT)"
        )
        if row:
            connection.execute(
                "INSERT INTO problem_reports VALUES (?, 'macos', '{}', 1, NULL)",
                (upgrade_data.REPORT_ID,),
            )


def test_report_state_reads_row_and_file_independently(tmp_path: Path) -> None:
    """Round 4 (Run D): a missing screenshot threw the row away, so a
    rewritten body_json was never named; and four columns were neither
    compared nor skipped."""
    _report_db(tmp_path, row=True)
    row, digest = upgrade_data.report_state(tmp_path)
    assert digest is None
    assert row == {
        "id": upgrade_data.REPORT_ID,
        "platform": "macos",
        "body_json": "{}",
        "has_screenshot": 1,
        "closed_at": None,
    }
    screenshot = tmp_path / "reports" / f"{upgrade_data.REPORT_ID}.jpg"
    screenshot.parent.mkdir()
    screenshot.write_bytes(b"seed-jpeg")
    row, digest = upgrade_data.report_state(tmp_path)
    assert row is not None and row["body_json"] == "{}"
    assert digest == hashlib.sha256(b"seed-jpeg").hexdigest()


def test_report_state_missing_row_still_reads_the_file(tmp_path: Path) -> None:
    _report_db(tmp_path, row=False)
    screenshot = tmp_path / "reports" / f"{upgrade_data.REPORT_ID}.jpg"
    screenshot.parent.mkdir()
    screenshot.write_bytes(b"seed-jpeg")
    row, digest = upgrade_data.report_state(tmp_path)
    assert row is None
    assert digest == hashlib.sha256(b"seed-jpeg").hexdigest()


def test_report_state_opens_the_database_read_only(tmp_path: Path) -> None:
    """A missing database is a SQLite error, not an empty one created
    by the read (round 4)."""
    with pytest.raises(ApiError):
        upgrade_data.report_state(tmp_path)
    assert not (tmp_path / "maxd.sqlite3").exists()


def test_the_settle_wait_waits_for_a_queued_run() -> None:
    """Round 4: the stable API also reports queued, and the snapshot
    treated it as settled."""
    states = iter(["queued", "running", "done"])

    def get(path: str) -> list[dict[str, str]]:
        if path == "/v1/conversations":
            return [{"id": "conv-1"}]
        return [{"id": "msg-1", "run_id": "run-1", "run_state": next(states)}]

    settled = upgrade_data._settled_conversations(SimpleNamespace(get=get))
    assert [item.row["id"] for item in settled] == ["conv-1"]
    assert list(states) == []


def test_seed_ideas_refreshes_once_and_checks_what_came_back() -> None:
    """Round 4: ideas are seeded by one manual refresh, which reserves
    the daily slot so no later start runs the daily job."""
    posted: list[str] = []
    served = [
        dict(idea, id=f"idea-{index}") for index, idea in enumerate(upgrade_ideas.SEEDED_IDEAS)
    ]

    def post(path: str, body: dict[str, str]) -> dict[str, str]:
        posted.append(path)
        return {"run_id": "run-1"}

    def get(path: str) -> list[dict[str, object]]:
        return served

    upgrade_ideas.seed_ideas(SimpleNamespace(post=post, get=get))
    assert posted == ["/v1/ideas/refresh"]
    wrong = [dict(idea, kind="chat", cron=None) for idea in served]

    def get_wrong(path: str) -> list[dict[str, object]]:
        return wrong

    with pytest.raises(ApiError):
        upgrade_ideas.seed_ideas(SimpleNamespace(post=post, get=get_wrong))
