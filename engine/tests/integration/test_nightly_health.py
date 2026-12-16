"""Task 619: the private health snapshot is once nightly and erased with Max."""

import asyncio
import json
import stat
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from maxd.api.app import create_app
from maxd.claude_updates import ClaudeUpdateStatus
from maxd.erase_gate import EraseGate
from maxd.erase_generation import ERASE_GENERATION
from maxd.nightly_health import NightlyHealth, write_due_report
from maxd.privacy.erase import erase_max
from maxd.settings import Settings
from maxd.store import ConversationStore
from maxd.store.db import connect
from maxd.store.goals import ScheduleStore
from support.waits import HANG_GUARD_SECONDS

_DUE = datetime(2026, 12, 15, 1, 0, tzinfo=UTC)  # 03:00 in Helsinki
_FIXTURE = "never-copy-this-fixture-chat-or-run"
_EXPECTED: dict[str, object] = {
    "local_day": "2026-12-15",
    "as_of": "2026-12-15T01:00:00+00:00",
    "last_24_hours": {"done": 1, "error": 0},
    "previous_24_hours": {"done": 0, "error": 0},
    "queued": 0,
    "running": 0,
    "claude_code": None,
    "repair_proposals": [],
}


def _seed(settings: Settings) -> None:
    chat = ConversationStore(settings.database_path).create_conversation(_FIXTURE)
    with connect(settings.database_path) as db:
        _ = db.execute(
            "INSERT INTO runs(id, conversation_id, status, created_at, finished_at)"
            " VALUES (?, ?, 'done', ?, ?)",
            (_FIXTURE, chat.id, "2026-12-14T20:00:00+00:00", "2026-12-14T20:01:00+00:00"),
        )


def _night(settings: Settings, gate: EraseGate | None = None) -> NightlyHealth:
    return NightlyHealth(settings, gate or EraseGate(), lambda: "Europe/Helsinki")


def test_latest_report_uses_local_night_and_survives_restart(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    _seed(settings)
    path = tmp_path / "health" / "latest.json"
    nightly = _night(settings)
    asyncio.run(nightly.check(_DUE - timedelta(minutes=1)))
    assert not path.exists()
    asyncio.run(nightly.check(_DUE))
    assert json.loads(path.read_bytes()) == _EXPECTED
    assert _FIXTURE not in path.read_text()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    original = path.read_bytes()
    asyncio.run(_night(settings).check(_DUE + timedelta(hours=5)))
    assert path.read_bytes() == original
    asyncio.run(_night(settings).check(_DUE + timedelta(days=3, hours=5)))
    assert json.loads(path.read_bytes())["local_day"] == "2026-12-18"
    assert list(path.parent.iterdir()) == [path]


def test_fall_back_hour_does_not_duplicate_a_snapshot(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    _seed(settings)
    path = tmp_path / "health" / "latest.json"
    first = datetime(2026, 10, 25, 0, 0, tzinfo=UTC)  # Helsinki 03:00, fold 0
    asyncio.run(_night(settings).check(first))
    original = path.read_bytes()
    asyncio.run(_night(settings).check(first + timedelta(hours=1)))
    assert path.read_bytes() == original


def test_erase_removes_the_report_and_rejects_an_old_job(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    _seed(settings)
    gate = EraseGate()
    nightly = _night(settings, gate)
    waiting = _night(settings, gate)
    path = tmp_path / "health" / "latest.json"
    with gate.held():
        asyncio.run(nightly.check(_DUE))
    assert not path.exists()
    asyncio.run(nightly.check(_DUE))
    _ = path.parent.joinpath(".health-interrupted.tmp").write_text("interrupted")
    epoch = ERASE_GENERATION.current()
    result = erase_max(settings)
    assert result.failed_paths == ()
    assert not path.parent.exists()
    assert not write_due_report(settings, date(2026, 12, 16), _DUE + timedelta(days=1), epoch)
    asyncio.run(waiting.check(_DUE + timedelta(hours=5)))
    assert not path.parent.exists()
    asyncio.run(waiting.check(_DUE + timedelta(days=1)))
    assert json.loads(path.read_bytes())["last_24_hours"] == {"done": 0, "error": 0}


def test_failed_replace_keeps_the_old_snapshot_and_retries(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    _seed(settings)
    nightly = _night(settings)
    path = tmp_path / "health" / "latest.json"
    asyncio.run(nightly.check(_DUE))
    original = path.read_bytes()
    tomorrow = _DUE + timedelta(days=1)
    with patch("maxd.nightly_health.os.replace", side_effect=OSError("test")):
        asyncio.run(nightly.check(tomorrow))
    assert path.read_bytes() == original
    assert list(path.parent.iterdir()) == [path]
    asyncio.run(nightly.check(tomorrow + timedelta(minutes=1)))
    assert path.read_bytes() == original
    asyncio.run(nightly.check(tomorrow + timedelta(minutes=15)))
    assert json.loads(path.read_bytes())["local_day"] == "2026-12-16"


def test_daemon_skips_while_held_and_catches_up_after_resume(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        path = tmp_path / "health" / "latest.json"
        ticks: asyncio.Queue[None] = asyncio.Queue()
        advance = asyncio.Event()

        class Clock:
            def now(self) -> datetime:
                return _DUE + timedelta(hours=5)

            async def sleep(self, seconds: float) -> None:
                ticks.put_nowait(None)
                await advance.wait()
                advance.clear()

        with (
            patch("maxd.api.app.SystemClock", return_value=Clock()),
            patch("maxd.api.lifespan.system_zone", return_value="Europe/Helsinki"),
        ):
            probes: list[None] = []

            async def versions() -> ClaudeUpdateStatus:
                probes.append(None)
                return ClaudeUpdateStatus("2.1.1", None, None, latest_error="release_timeout")

            app = create_app(settings, None)
            app.state.health_update_probe = versions
            store = ScheduleStore(settings.database_path)
            _ = store.set_scheduler_hold(True)
            async with app.router.lifespan_context(app), asyncio.timeout(HANG_GUARD_SECONDS):
                await ticks.get()
                assert not path.exists()
                assert not probes
                _ = store.set_scheduler_hold(False)
                advance.set()
                await ticks.get()
                report = json.loads(path.read_bytes())
                assert report["local_day"] == "2026-12-15"
                assert report["claude_code"]["installed"] == "2.1.1"
                assert report["claude_code"]["latest_error"] == "release_timeout"
                [idea] = report["repair_proposals"]
                assert idea["check"] == "claude_published_version"
                assert idea["proposal"] == "check_release_connection"
                assert idea["owner_step"].startswith("Open https://github.com/")
                assert len(probes) == 1

    asyncio.run(scenario())
