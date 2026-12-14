"""Schema migrations from 21 on, appended to ``store.migrations.MIGRATIONS``.

Same rules as there: append, never edit one that has shipped.
"""

HANDS_MIGRATIONS: tuple[str, ...] = (
    # Migration 21 (task 340): owner steering. A queued owner message a
    # running chat run took in at a tool boundary ends done without its
    # own reply; steered_into names the run that received it. Nullable,
    # so every other run keeps NULL. Additive only.
    """
    ALTER TABLE runs ADD COLUMN steered_into TEXT REFERENCES runs(id);
    """,
    # Migration 22 (task 341): the Claude model and effort one schedule may
    # pin for its runs. NULL follows the settings; an empty model and
    # 'default' ask the CLI for its own choice. Additive only.
    """
    ALTER TABLE schedules ADD COLUMN model TEXT
        CHECK (model IS NULL OR length(model) <= 100);
    ALTER TABLE schedules ADD COLUMN effort TEXT
        CHECK (effort IS NULL OR effort IN ('default', 'low', 'medium', 'high'));
    """,
    # Migration 23 (task 565): a conversation's kind is stored, set at
    # creation, instead of deriving its origin from its runs. Backfill:
    # engine where title_kind names an engine job, schedule where the old
    # derivation (a run with a schedule_id) said scheduled, chat
    # otherwise. The default keeps older writers that name no kind
    # creating owner chats; every current writer sets it explicitly.
    """
    ALTER TABLE conversations ADD COLUMN kind TEXT NOT NULL DEFAULT 'chat'
        CHECK (kind IN ('chat', 'schedule', 'engine'));
    UPDATE conversations SET kind = CASE
        WHEN title_kind IN ('ideas', 'memory_tidy') THEN 'engine'
        WHEN EXISTS (SELECT 1 FROM runs r
            WHERE r.conversation_id = conversations.id
            AND r.schedule_id IS NOT NULL) THEN 'schedule'
        ELSE 'chat' END;
    CREATE INDEX conversations_kind_title_kind
        ON conversations(kind, title_kind, created_at, id);
    """,
    # Migration 24 (task 566): every schedule runs in one home chat.
    # ``schedules.conversation_id`` points at it; deleting the home
    # chat nulls the pointer (ON DELETE SET NULL) and the next run
    # creates a fresh dedicated chat. Existing schedules keep NULL
    # (no backfill) and get a dedicated home on their next run. A
    # scheduled run's user turn is stored with kind
    # 'scheduled_event' so history bounding and the API can tell it
    # from an owner turn without a join; every other message keeps
    # NULL.
    """
    ALTER TABLE schedules ADD COLUMN conversation_id TEXT
        REFERENCES conversations(id) ON DELETE SET NULL;
    ALTER TABLE messages ADD COLUMN kind TEXT
        CHECK (kind IS NULL OR kind = 'scheduled_event');
    """,
    # Migration 25 (task 576): secret cards the owner answers in chat.
    # The row holds only what the card may show and how it ended; there
    # is no value column, because the typed secret goes from the app
    # to the vault seam and is never stored, evented or logged by the
    # engine. `entry_ref` is the opaque vault ref once saved.
    # Additive only.
    """
    CREATE TABLE secret_requests (
        id TEXT PRIMARY KEY NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs(id),
        label TEXT NOT NULL,
        reason TEXT NOT NULL,
        site TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('password', 'api_key', 'code')),
        status TEXT NOT NULL
            CHECK (status IN ('pending', 'saved', 'cancelled', 'expired')),
        entry_ref TEXT,
        created_at TEXT NOT NULL,
        decided_at TEXT,
        decided_by_device INTEGER REFERENCES devices(id),
        decided_credential_kind TEXT
            CHECK (decided_credential_kind IN ('bearer', 'device_proof')),
        CHECK ((status = 'saved') = (entry_ref IS NOT NULL))
    );
    CREATE INDEX secret_requests_status_created
        ON secret_requests(status, created_at);
    CREATE UNIQUE INDEX secret_request_once_pending
        ON secret_requests(run_id) WHERE status = 'pending';
    """,
    # Migration 26 (task 244): nullable links and completion history.
    # Landed on main in #378, in store.migrations there; it lives here
    # with migrations 21 on, so neither file grows past its size limit.
    """
    ALTER TABLE goals ADD COLUMN parent_id TEXT REFERENCES goals(id) ON DELETE RESTRICT
        CHECK (parent_id IS NULL OR parent_id <> id);
    ALTER TABLE goals ADD COLUMN previous_status TEXT
        CHECK (previous_status IN ('tracking', 'active'));
    CREATE INDEX goals_parent_id ON goals(parent_id);
    """,
    # Migration 27 (task 248): composer attachments (docs/composer-attachments.md).
    # One row per stored file; the file itself is attachments/<id> under the
    # data dir. message_id is null until the message that carries the file is
    # inserted, in that message's own transaction. Additive only: no existing
    # table changes shape. The size bound is the largest single file any kind
    # allows (20 MiB), an image always carries both dimensions, and a PDF its
    # page count, so a message's page total is checked without reading files.
    """
    CREATE TABLE attachments (
        id TEXT PRIMARY KEY NOT NULL,
        conversation_id TEXT NOT NULL REFERENCES conversations(id),
        message_id TEXT REFERENCES messages(id),
        kind TEXT NOT NULL CHECK (kind IN ('image', 'pdf', 'text')),
        name TEXT NOT NULL,
        media_type TEXT NOT NULL,
        byte_size INTEGER NOT NULL CHECK (byte_size BETWEEN 1 AND 20971520),
        sha256 TEXT NOT NULL,
        width INTEGER CHECK (width IS NULL OR width > 0),
        height INTEGER CHECK (height IS NULL OR height > 0),
        page_count INTEGER CHECK (page_count IS NULL OR page_count > 0),
        created_at TEXT NOT NULL,
        CHECK ((kind = 'image') = (width IS NOT NULL)),
        CHECK ((kind = 'image') = (height IS NOT NULL)),
        CHECK ((kind = 'pdf') = (page_count IS NOT NULL))
    );
    CREATE INDEX attachments_message ON attachments(message_id);
    CREATE INDEX attachments_conversation ON attachments(conversation_id);
    CREATE INDEX attachments_unclaimed_created
        ON attachments(created_at) WHERE message_id IS NULL;
    CREATE TABLE attachment_admissions (
        device_id INTEGER NOT NULL REFERENCES devices(id),
        received_at REAL NOT NULL
    );
    CREATE INDEX attachment_admissions_device_window
        ON attachment_admissions(device_id, received_at);
    CREATE INDEX attachment_admissions_expiry ON attachment_admissions(received_at);
    """,
    # Migration 28 (task 338): history across turns. An assistant message
    # keeps a short digest of the tool calls its run made and what they
    # returned, so a later run still sees a fact an earlier tool found.
    # A conversation keeps the folded summary of its older turns and the
    # id of the last message that summary covers, once its history passes
    # the budget (maxd.agent.history). All nullable; older rows read as
    # no digest and no summary. Additive only. Renumbered 28 at the
    # merge after attachments took 27 on main (#375).
    """
    ALTER TABLE messages ADD COLUMN tool_digest TEXT;
    ALTER TABLE conversations ADD COLUMN history_summary TEXT;
    ALTER TABLE conversations ADD COLUMN history_summary_through TEXT;
    """,
    # Migration 29 (task 448): the scheduler-wide hold. One singleton row,
    # like permission_policy, so "pause all schedules" survives a restart
    # instead of silently resuming on the next launch. No row is inserted:
    # a missing row reads as not paused, and the first PUT creates it.
    # Additive only. Renumbered 29 at the merge after history took 28 on
    # main (#445).
    """
    CREATE TABLE scheduler_state (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        paused INTEGER NOT NULL CHECK (paused IN (0, 1)),
        updated_at TEXT NOT NULL
    );
    """,
    # No reserved migration numbers and no placeholder migrations, ever
    # (postoffice msg 3786): a migration takes the next free number when
    # its PR lands, so a store never records a version whose real
    # migrations it has not run. After main's migrations 27 (attachments),
    # 28 (history) and 29 (scheduler hold), this PR's taint and
    # run_commands migrations are 30 and 31.
    # Migration 30 (task 319): conversation taint. Untrusted text (a web
    # page, a web search, another app's window) has entered the
    # conversation; it never clears. Existing conversations that already
    # used one of those tools start tainted, because their history replays
    # into every later turn: the backfill reads the stored tool calls with
    # the names maxd.agent.taint.taints_conversation knows today, plus
    # memory_recall: a historical recall carries no hit provenance, so its
    # caller starts tainted conservatively even though new recalls mark
    # only on a tainted hit. A row whose data is not JSON is skipped,
    # never fails the migration. Edited in place before shipping (PR #312
    # review): migration 30 has reached no install yet.
    """
    ALTER TABLE conversations ADD COLUMN tainted INTEGER NOT NULL DEFAULT 0
        CHECK (tainted IN (0, 1));
    UPDATE conversations SET tainted = 1 WHERE id IN (
        SELECT r.conversation_id FROM runs r JOIN run_events e ON e.run_id = r.id
        WHERE e.type = 'tool_call' AND (
            CASE WHEN json_valid(e.data) THEN json_extract(e.data, '$.name') END
                IN ('web_search', 'web_fetch', 'desktop_look', 'desktop_act',
                    'calendar_events', 'reminders_list', 'memory_recall')
            OR substr(
                CASE WHEN json_valid(e.data) THEN json_extract(e.data, '$.name') END, 1, 8
            ) = 'browser_'
        )
    );
    """,
    # Migration 31 (task 320): the run_commands permission category, for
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
)
