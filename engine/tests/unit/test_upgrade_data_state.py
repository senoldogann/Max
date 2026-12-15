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

#: The JSON the stand-in client answers with (the scripts' own type is in a module loaded by path).
type _Json = bool | int | float | str | list[_Json] | dict[str, _Json] | None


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
upgrade_manifest = _load("upgrade_manifest")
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
    state = upgrade_data.report_state(tmp_path)
    assert state.screenshot_sha256 is None and state.row_error is None
    assert state.row == {
        "id": upgrade_data.REPORT_ID,
        "platform": "macos",
        "body_json": "{}",
        "has_screenshot": 1,
        "closed_at": None,
    }
    screenshot = tmp_path / "reports" / f"{upgrade_data.REPORT_ID}.jpg"
    screenshot.parent.mkdir()
    screenshot.write_bytes(b"seed-jpeg")
    state = upgrade_data.report_state(tmp_path)
    assert state.row is not None and state.row["body_json"] == "{}"
    assert state.screenshot_sha256 == hashlib.sha256(b"seed-jpeg").hexdigest()


def test_report_state_missing_row_still_reads_the_file(tmp_path: Path) -> None:
    _report_db(tmp_path, row=False)
    screenshot = tmp_path / "reports" / f"{upgrade_data.REPORT_ID}.jpg"
    screenshot.parent.mkdir()
    screenshot.write_bytes(b"seed-jpeg")
    state = upgrade_data.report_state(tmp_path)
    assert state.row is None and state.row_error is None
    assert state.screenshot_sha256 == hashlib.sha256(b"seed-jpeg").hexdigest()


def test_report_state_opens_the_database_read_only(tmp_path: Path) -> None:
    """A missing database is a SQLite error, not an empty one created
    by the read (round 4); it returns in ``error`` with the screenshot
    digest still read, so verify prints no false screenshot line
    (round 5). Fails on e12fee7f: ApiError, digest thrown away."""
    screenshot = tmp_path / "reports" / f"{upgrade_data.REPORT_ID}.jpg"
    screenshot.parent.mkdir()
    screenshot.write_bytes(b"seed-jpeg")
    state = upgrade_data.report_state(tmp_path)
    assert state.row is None and state.row_error is not None
    assert state.screenshot_sha256 == hashlib.sha256(b"seed-jpeg").hexdigest()
    assert not (tmp_path / "maxd.sqlite3").exists()


def test_report_state_unreadable_screenshot_returns_its_error_and_the_row(
    tmp_path: Path,
) -> None:
    """Only a missing screenshot reads as missing; a directory in its
    place is an error. Task 410 (fifth re-check of the upgrade smoke):
    that error was raised, so the row was never read and verify named
    only the read failure, never a changed row. Fails before the fix:
    ApiError instead of a ReportState."""
    _report_db(tmp_path, row=True)
    (tmp_path / "reports" / f"{upgrade_data.REPORT_ID}.jpg").mkdir(parents=True)
    state = upgrade_data.report_state(tmp_path)
    assert state.row is not None and state.row["platform"] == "macos"
    assert state.screenshot_sha256 is None and state.row_error is None
    assert state.screenshot_error is not None and "Is a directory" in state.screenshot_error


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
    served: list[dict[str, _Json]] = [
        dict(idea, id=f"idea-{index}") for index, idea in enumerate(upgrade_ideas.SEEDED_IDEAS)
    ]

    def post(path: str, body: dict[str, str]) -> dict[str, str]:
        posted.append(path)
        return {"run_id": "run-1"}

    def get(path: str) -> list[dict[str, _Json]]:
        return served

    upgrade_ideas.seed_ideas(SimpleNamespace(post=post, get=get))
    assert posted == ["/v1/ideas/refresh"]
    wrong = [dict(idea, kind="chat", cron=None) for idea in served]

    def get_wrong(path: str) -> list[dict[str, _Json]]:
        return wrong

    with pytest.raises(ApiError):
        upgrade_ideas.seed_ideas(SimpleNamespace(post=post, get=get_wrong))


def test_seed_ideas_leaves_out_the_starter_old_already_offered() -> None:
    """Round 5 blocker (run A12): stable-20261212 offers the morning
    summary starter on OLD's first start, so the refresh returns four
    ideas and ``len == 3`` never held. One starter is left out of the
    count; two fail, naming them. Fails on e12fee7f: the four-idea
    case waits out the 30 s deadline and raises "seeded 4 ideas"."""
    starter: dict[str, _Json] = {
        "id": "idea-starter",
        "title": "Morning summary",
        "kind": "schedule",
        "cron": "30 8 * * *",  # STARTER_IDEA_CRON, literal so this fails on e12fee7f too
    }
    served: list[dict[str, _Json]] = [
        starter,
        *[dict(idea, id=f"idea-{index}") for index, idea in enumerate(upgrade_ideas.SEEDED_IDEAS)],
    ]

    def post(path: str, body: dict[str, str]) -> dict[str, str]:
        return {"run_id": "run-1"}

    def get(path: str) -> list[dict[str, _Json]]:
        return served

    upgrade_ideas.seed_ideas(SimpleNamespace(post=post, get=get))
    served.append(dict(starter, id="idea-starter-2"))
    with pytest.raises(ApiError, match="2 morning summary starters"):
        upgrade_ideas.seed_ideas(SimpleNamespace(post=post, get=get))


def test_a_row_served_twice_is_a_problem() -> None:
    """Round 5: row_differences built now_by_id as a dict, so a row
    served twice with the same id passed. Fails on e12fee7f: no
    problems."""
    before = [{"id": "a", "value": 1}, {"id": "b", "value": 2}]
    problems, _ = upgrade_manifest.row_differences(before, [*before, {"id": "a", "value": 1}])
    assert problems == ["id a served twice"]


def test_the_build_match_rule_is_the_apps() -> None:
    matches = sys.modules["upgrade_client"].build_matches
    assert matches({"engine_build": "abc", "engine_version": "1.0"}, "abc")
    assert not matches({"engine_build": "abc", "engine_version": "1.0"}, "1.0")
    assert matches({"engine_build": None, "engine_version": "1.0"}, "1.0")
    assert not matches({"engine_version": "1.0"}, "abc")
