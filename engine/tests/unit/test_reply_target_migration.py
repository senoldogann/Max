"""Task 645: a result item on a reply must name its source message."""

import sqlite3
from contextlib import closing

import pytest

from maxd.store import db, migrations

# The closed numbered list: the last shipped schema before task 645's keyed migration,
# including the task 641 reply columns.
_BEFORE_REPLY_CHECK = migrations.NUMBERED_COUNT
_BAD_INSERT = """
INSERT INTO messages (id, conversation_id, role, text, created_at, reply_to_item_id)
VALUES ('orphan', 'chat', 'user', 'Follow up', '2026-12-15', 'card')
"""


def _seed_previous_schema(connection: sqlite3.Connection) -> None:
    with connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        for sql in migrations.MIGRATIONS[:_BEFORE_REPLY_CHECK]:
            connection.executescript(sql)
        connection.execute(f"PRAGMA user_version = {_BEFORE_REPLY_CHECK}")
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) "
            "VALUES ('chat', 'Chat', '2026-12-15')"
        )
        connection.execute(
            """INSERT INTO messages (id, conversation_id, role, text, created_at,
                  reply_to_message_id, reply_to_item_id, reply_to_option_id, origin)
               VALUES ('original', 'chat', 'assistant', 'A result', '2026-12-15',
                       NULL, NULL, NULL, 'idea'),
                      ('reply', 'chat', 'user', 'Follow up', '2026-12-15',
                       'original', 'card', '2', NULL),
                      ('removed', 'chat', 'user', 'Past reply', '2026-12-15',
                       'deleted-target', 'old-card', NULL, NULL)"""
        )
        connection.execute(
            """INSERT INTO attachments (id, conversation_id, message_id, kind, name,
                   media_type, byte_size, sha256, created_at)
               VALUES ('attachment', 'chat', 'original', 'text', 'notes.txt',
                       'text/plain', 10, 'digest', '2026-12-15')"""
        )
    connection.execute("PRAGMA foreign_keys = ON")


@pytest.mark.parametrize(
    "statement",
    [_BAD_INSERT, "UPDATE messages SET reply_to_message_id = NULL WHERE id = 'reply'"],
    ids=["insert", "update"],
)
def test_result_item_requires_a_source_message(statement: str) -> None:
    with closing(sqlite3.connect(":memory:")) as connection:
        _seed_previous_schema(connection)
        db.migrate(connection)
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            connection.execute(statement)


def test_upgrade_keeps_replies_including_a_deleted_target() -> None:
    """Columns compared by name since task 783 adds messages.source."""
    with closing(sqlite3.connect(":memory:")) as connection:
        _seed_previous_schema(connection)
        old_columns = [row[1] for row in connection.execute("PRAGMA table_info(messages)")]
        selected = ", ".join(old_columns)
        before = connection.execute(f"SELECT {selected} FROM messages ORDER BY id").fetchall()
        db.migrate(connection)
        assert (
            connection.execute(f"SELECT {selected} FROM messages ORDER BY id").fetchall() == before
        )
        # A later migration may add a column (tasks 460 and 691 add location_json and source); the
        # upgrade leaves it empty on every existing row.
        added = [
            row[1]
            for row in connection.execute("PRAGMA table_info(messages)")
            if row[1] not in old_columns
        ]
        for column in added:
            assert connection.execute(
                f"SELECT COUNT(*) FROM messages WHERE {column} IS NOT NULL"
            ).fetchone() == (0,)
        assert connection.execute("SELECT COUNT(*) FROM messages").fetchone() == (len(before),)
        assert connection.execute(
            "SELECT message_id FROM attachments WHERE id = 'attachment'"
        ).fetchone() == ("original",)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        indexes = {row[1] for row in connection.execute("PRAGMA index_list(messages)")}
        assert {"messages_run_role", "messages_conversation_created"} <= indexes


def test_rejected_upgrade_keeps_the_old_schema_and_data() -> None:
    with closing(sqlite3.connect(":memory:")) as connection:
        _seed_previous_schema(connection)
        with connection:
            connection.execute(_BAD_INSERT)
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            db.migrate(connection)
        assert connection.execute("PRAGMA user_version").fetchone() == (_BEFORE_REPLY_CHECK,)
        assert connection.execute(
            "SELECT reply_to_item_id FROM messages WHERE id = 'orphan'"
        ).fetchone() == ("card",)
        assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)
