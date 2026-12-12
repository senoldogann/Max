"""Schema migrations from 21 on, appended to ``store.migrations.MIGRATIONS``.

Same rules as there: append, never edit one that has shipped.
"""

HANDS_MIGRATIONS: tuple[str, ...] = (
    # Migration 21 (task 319): conversation taint. Untrusted text (a web
    # page, a web search, another app's window) has entered the
    # conversation; it never clears. Existing conversations that already
    # used one of those tools start tainted, because their history replays
    # into every later turn: the backfill reads the stored tool calls with
    # the names maxd.agent.taint.taints_conversation knows today. A row
    # whose data is not JSON is skipped, never fails the migration.
    """
    ALTER TABLE conversations ADD COLUMN tainted INTEGER NOT NULL DEFAULT 0
        CHECK (tainted IN (0, 1));
    UPDATE conversations SET tainted = 1 WHERE id IN (
        SELECT r.conversation_id FROM runs r JOIN run_events e ON e.run_id = r.id
        WHERE e.type = 'tool_call' AND (
            CASE WHEN json_valid(e.data) THEN json_extract(e.data, '$.name') END
                IN ('web_search', 'desktop_look', 'desktop_act')
            OR substr(
                CASE WHEN json_valid(e.data) THEN json_extract(e.data, '$.name') END, 1, 8
            ) = 'browser_'
        )
    );
    """,
)
