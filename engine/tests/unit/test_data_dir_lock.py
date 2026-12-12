"""A second maxd on one data directory stops before it opens the store.

Before the lock, a second start ran the migrations, marked the live runs of
the serving engine interrupted and deleted their prompt files, and only then
failed to bind the port. The lock is taken in ``main()``, never in the app
factory, so tests and benchmarks still build apps in-process on directories
of their own.
"""

import errno
import fcntl
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import maxd.main
from maxd.api import create_app
from maxd.data_dir_lock import LOCK_FILE_NAME, DataDirLock
from maxd.main import main
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore


def _schema_version(database_path: Path) -> int:
    with sqlite3.connect(database_path) as connection:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])


def _entries(data_dir: Path) -> list[tuple[str, int, int]]:
    """Every entry of the data directory the refused start must leave alone."""
    kept = (path for path in data_dir.iterdir() if path.name not in {LOCK_FILE_NAME, "logs"})
    return sorted((path.name, path.stat().st_mtime_ns, path.stat().st_mode) for path in kept)


def test_second_maxd_on_a_held_data_dir_exits_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MAX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MAX_LOG_DIR", str(tmp_path / "logs"))

    def refuse_start(*_arguments: object) -> None:
        raise AssertionError("maxd reached the listeners with the data dir lock held")

    monkeypatch.setattr(maxd.main, "serve_listeners", refuse_start)

    store = RunStore(tmp_path / "maxd.sqlite3")
    conversation = ConversationStore(tmp_path / "maxd.sqlite3").create_conversation("A chat")
    created = store.create_run(conversation.id)
    prompt = tmp_path / ".system-prompt-live.txt"
    prompt.write_text("SOUL\nMEMORY\n", encoding="utf-8")
    schema = _schema_version(tmp_path / "maxd.sqlite3")

    held = DataDirLock(tmp_path)
    assert held.acquire()
    before = _entries(tmp_path)

    with pytest.raises(SystemExit) as raised:
        main([])

    assert raised.value.code == 1
    assert _entries(tmp_path) == before
    running = store.get_run(created.id)
    assert running is not None
    assert running.status == "running"
    assert prompt.read_text(encoding="utf-8") == "SOUL\nMEMORY\n"
    assert _schema_version(tmp_path / "maxd.sqlite3") == schema
    printed = capsys.readouterr().out.splitlines()
    lines = [json.loads(line) for line in printed if line.startswith("{")]
    errors = [line for line in lines if line["level"] == "error"]
    assert [line["message"] for line in errors] == ["data_dir_in_use"]
    assert errors[0]["data_dir"] == str(tmp_path)


def test_a_failing_lock_call_is_raised_not_reported_as_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_locks_left(_descriptor: int, _operation: int) -> None:
        raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(fcntl, "flock", no_locks_left)

    with pytest.raises(OSError) as raised:
        DataDirLock(tmp_path).acquire()

    assert raised.value.errno == errno.ENOLCK


def test_lock_is_released_on_exit(tmp_path: Path) -> None:
    script = "\n".join(
        (
            "import sys",
            "from pathlib import Path",
            "from maxd.data_dir_lock import DataDirLock",
            "lock = DataDirLock(Path(sys.argv[1]))",
            "print('held' if lock.acquire() else 'refused')",
        )
    )
    completed = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    assert completed.stdout.strip() == "held"
    # The file stays (deleting a lock file is a race); the lock does not.
    assert (tmp_path / LOCK_FILE_NAME).exists()
    assert DataDirLock(tmp_path).acquire()


def test_the_app_factory_does_not_take_the_lock(tmp_path: Path) -> None:
    held = DataDirLock(tmp_path)
    assert held.acquire()

    create_app(Settings(data_dir=tmp_path), None)
