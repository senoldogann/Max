"""Never ask mode on the policy row, and its decided kind (task 830).

``permission_policy.never_ask`` starts off (0) on every existing row; the
gate does not read it yet (a later slice), so this lands with no behaviour
change. The approvals table is rebuilt to widen the
``decided_credential_kind`` CHECK with ``never_ask``, the marker a pending
card resolved by the mode will carry instead of a phantom owner tap, in
the documented rebuild order (foreign_keys off and foreign_key_check in
migrate); every row, decided or pending, is copied unchanged.
"""

SQL = """
    ALTER TABLE permission_policy ADD COLUMN never_ask INTEGER NOT NULL DEFAULT 0
        CHECK (never_ask IN (0, 1));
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
            CHECK (decided_credential_kind IN ('bearer', 'device_proof', 'never_ask'))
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
