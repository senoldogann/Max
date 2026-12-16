"""Task 912: upgrade and rollback must preserve drafts from the shipped old engine."""

import io
import json
import sqlite3
import subprocess
import sys
import tarfile
from contextlib import closing
from dataclasses import astuple
from pathlib import Path

import pytest

from maxd.store import migrations
from maxd.store.db import initialize_database
from maxd.store.message_drafts import MessageDraftStore
from support.waits import HANG_GUARD_SECONDS

_REPO = Path(__file__).resolve().parents[3]
_OLD_TAG = "stable-20261216"
_OLD_COMMIT = "fab58a952cd4e12a993b2e95fa2a81373f87d494"
_OLD_SCHEMA = 66
_MIGRATION = "m20261216210704_draft_delivery"

# An isolated interpreter imports the old database and draft implementations
# from the tagged tree, not the current editable package or a mocked version.
_OLD_ENGINE = """
import json
import sys
from contextlib import closing
from dataclasses import astuple
from pathlib import Path

source, database, action, *ids = sys.argv[1:]
sys.path.insert(0, source)
from maxd.store import ConversationStore, RunStore, db
from maxd.store.message_drafts import MessageDraftStore

assert Path(db.__file__).is_relative_to(source)
path = Path(database)
try:
    db.initialize_database(path)
except db.NewerDatabaseError as error:
    assert action == 'refuse', error
    print(json.dumps([error.stored_version, error.known_version]))
    raise SystemExit(0)
assert action != 'refuse', 'the old engine opened the upgraded database'
store = MessageDraftStore(path)
if action == 'seed':
    chat = ConversationStore(path).create_conversation('Synthetic draft migration')
    run = RunStore(path).create_run(chat.id)
    ids = []
    for status in ('pending', 'sent', 'discarded'):
        draft = store.create(chat.id, run.id, 'recipient@example.invalid', f'Fixture {status}')
        ids.append(draft.id)
        # Seed history without executing a send or dispatching a run.
        with closing(db.connect(path)) as connection, connection:
            connection.execute(
                'UPDATE message_drafts SET status = ? WHERE id = ?', (status, draft.id)
            )
print(json.dumps([astuple(store.get(draft_id)) for draft_id in ids], default=str))
"""


@pytest.fixture(scope="module")
def old_draft_engine(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("old-draft-engine")
    tag = subprocess.run(
        ["git", "rev-parse", "--verify", f"{_OLD_TAG}^{{commit}}"],
        cwd=_REPO,
        capture_output=True,
        text=True,
        timeout=HANG_GUARD_SECONDS,
    )
    assert tag.returncode == 0, f"Fetch {_OLD_TAG} before the draft upgrade test: {tag.stderr}"
    assert tag.stdout.strip() == _OLD_COMMIT, f"Unexpected {_OLD_TAG} commit: {tag.stdout}"
    archive = subprocess.run(
        ["git", "archive", _OLD_COMMIT, "engine/src/maxd"],
        cwd=_REPO,
        capture_output=True,
        check=True,
        timeout=HANG_GUARD_SECONDS,
    )
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as source:
        source.extractall(root, filter="data")
    return root / "engine" / "src"


def _previous(source: Path, database: Path, action: str, *ids: str) -> str:
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", _OLD_ENGINE, str(source), str(database), action, *ids],
        env={"HOME": str(database.parent)},
        capture_output=True,
        text=True,
        timeout=HANG_GUARD_SECONDS,
    )
    assert result.returncode == 0, f"Old draft engine could not {action}: {result.stderr}"
    return result.stdout.strip()


def _snapshot(database: Path) -> tuple[int, tuple[str, ...]]:
    with closing(sqlite3.connect(database)) as connection:
        (version,) = connection.execute("PRAGMA user_version").fetchone()
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        return int(version), tuple(connection.iterdump())


def test_draft_upgrade_preserves_rows_and_previous_engine_recovers_from_backup(
    tmp_path: Path, old_draft_engine: Path
) -> None:
    """The #1095 rollout promised this before it had a committed two-way test."""
    database, backup = tmp_path / "maxd.sqlite3", tmp_path / "before-upgrade.sqlite3"
    seeded = json.loads(_previous(old_draft_engine, database, "seed"))
    ids = [row[0] for row in seeded]
    assert [row[5] for row in seeded] == ["pending", "sent", "discarded"]
    before = _snapshot(database)
    assert before[0] == _OLD_SCHEMA
    with (
        closing(sqlite3.connect(database)) as original,
        closing(sqlite3.connect(backup)) as saved,
    ):
        original.backup(saved)

    initialize_database(database)
    after = _snapshot(database)
    assert after[0] == migrations.known_count() > _OLD_SCHEMA
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute(
            "SELECT id FROM keyed_migrations WHERE id = ?", (_MIGRATION,)
        ).fetchall() == [(_MIGRATION,)]
        assert connection.execute("SELECT claim FROM message_drafts").fetchall() == [(None,)] * 3
    store = MessageDraftStore(database)
    current = [store.get(draft_id) for draft_id in ids]
    assert all(draft is not None for draft in current)
    assert (
        json.loads(json.dumps([astuple(draft) for draft in current if draft], default=str))
        == seeded
    )

    assert json.loads(_previous(old_draft_engine, database, "refuse")) == [after[0], _OLD_SCHEMA]
    assert _snapshot(database) == after

    backup.replace(database)
    assert json.loads(_previous(old_draft_engine, database, "read", *ids)) == seeded
    assert _snapshot(database) == before
