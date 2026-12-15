"""The run_commands permission category (task 320).

For the shell and the file writes outside the workspace that come later.
Every existing policy row gets Inherit, which asks in Ask Risky and allows in
Full Auto unless the conversation is tainted. The approvals table is rebuilt
to widen its category CHECK, in the documented order the permission-enforcement
rebuild used (foreign_keys off and foreign_key_check in migrate); every row,
decided or pending, is copied unchanged.
"""

SQL = """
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
    """
