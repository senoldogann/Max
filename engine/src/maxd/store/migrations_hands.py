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
                IN ('web_search', 'desktop_look', 'desktop_act',
                    'calendar_events', 'reminders_list')
            OR substr(
                CASE WHEN json_valid(e.data) THEN json_extract(e.data, '$.name') END, 1, 8
            ) = 'browser_'
        )
    );
    """,
    # Migration 22 (task 320): the run_commands permission category, for
    # the shell and the file writes outside the workspace that come later.
    # Every existing policy row gets Inherit, which asks in Ask Risky and
    # allows in Full Auto unless the conversation is tainted. The approvals
    # table is rebuilt to widen its category CHECK, in the documented order
    # migration 12 used (foreign_keys off and foreign_key_check in migrate);
    # every row, decided or pending, is copied unchanged.
    """
    ALTER TABLE permission_policy ADD COLUMN "run_commands" TEXT NOT NULL DEFAULT 'inherit'
        CHECK ("run_commands" IN ('inherit', 'allow', 'ask', 'block'));
    CREATE TABLE approvals_new (
        id TEXT PRIMARY KEY NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs(id),
        tool TEXT NOT NULL,
        category TEXT NOT NULL CHECK (category IN (
            'web_browsing', 'desktop_control', 'memory', 'payment', 'send',
            'delete', 'system_settings', 'run_commands'
        )),
        categories_json TEXT NOT NULL CHECK (
            json_type(categories_json) = 'array'
            AND json_array_length(categories_json) >= 1
        ),
        summary TEXT NOT NULL,
        target_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'allowed', 'denied', 'expired')),
        created_at TEXT NOT NULL,
        decided_at TEXT,
        decided_by_device INTEGER REFERENCES devices(id),
        decided_credential_kind TEXT
            CHECK (decided_credential_kind IN ('bearer', 'device_proof'))
    );
    INSERT INTO approvals_new (
        id, run_id, tool, category, categories_json, summary, target_json,
        status, created_at, decided_at, decided_by_device, decided_credential_kind
    )
    SELECT id, run_id, tool, category, categories_json, summary, target_json,
        status, created_at, decided_at, decided_by_device, decided_credential_kind
    FROM approvals;
    DROP TABLE approvals;
    ALTER TABLE approvals_new RENAME TO approvals;
    CREATE INDEX approvals_status_created ON approvals(status, created_at);
    CREATE INDEX approvals_run_status ON approvals(run_id, status);
    CREATE UNIQUE INDEX approval_once_pending ON approvals(run_id) WHERE status = 'pending';
    """,
    # Migration 23 (task 322): files a tainted conversation wrote in the Max
    # workspace, by device and inode (the path is kept for the owner to
    # read). A conversation that reads such a file is tainted in turn. A
    # whole-file write by an untainted conversation gives the file a new
    # inode with no row, which clears it. Lookups go by inode alone: a
    # volume's device number can change across restarts, and a false match
    # only taints more.
    """
    CREATE TABLE tainted_files (
        device INTEGER NOT NULL,
        inode INTEGER NOT NULL,
        path TEXT NOT NULL,
        marked_at TEXT NOT NULL,
        PRIMARY KEY (device, inode)
    ) WITHOUT ROWID;
    CREATE INDEX tainted_files_inode ON tainted_files(inode);
    """,
)
