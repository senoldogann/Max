"""Schema migrations, in order.

One SQLite file holds the whole store. Migrations are keyed by
``PRAGMA user_version``: append a new SQL statement to ``MIGRATIONS`` and
never edit one that has shipped. ``store.db`` runs them.
"""

from maxd.store.skills_migration import SKILLS_SCHEMA

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE devices (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        token_hash TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        revoked_at TEXT
    )
    """,
    """
    CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        title TEXT,
        created_at TEXT NOT NULL
    );
    CREATE TABLE messages (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id),
        role TEXT NOT NULL,
        text TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE runs (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id),
        status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        finished_at TEXT
    );
    CREATE TABLE run_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL REFERENCES runs(id),
        type TEXT NOT NULL,
        data TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE goals (
        id TEXT PRIMARY KEY NOT NULL,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('tracking', 'active', 'done')),
        progress_note TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE schedules (
        id TEXT PRIMARY KEY NOT NULL,
        goal_id TEXT REFERENCES goals(id) ON DELETE RESTRICT,
        prompt TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('cron', 'once')),
        cron TEXT,
        run_at TEXT,
        timezone TEXT NOT NULL,
        needs_desktop INTEGER NOT NULL CHECK (needs_desktop IN (0, 1)),
        approval_mode TEXT NOT NULL CHECK (approval_mode IN ('full_auto', 'ask_risky')),
        provider TEXT NOT NULL
            CHECK (provider IN ('claude-subscription', 'claude-api', 'opencode-go')),
        enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
        last_slot TEXT,
        created_at TEXT NOT NULL,
        CHECK (
            (kind = 'cron' AND cron IS NOT NULL AND run_at IS NULL)
            OR (kind = 'once' AND cron IS NULL AND run_at IS NOT NULL)
        )
    );
    CREATE INDEX schedules_goal_id ON schedules(goal_id);
    """,
    """
    ALTER TABLE runs ADD COLUMN approval_mode TEXT NOT NULL DEFAULT 'full_auto'
        CHECK (approval_mode IN ('full_auto', 'ask_risky'));
    ALTER TABLE runs ADD COLUMN provider TEXT;
    ALTER TABLE runs ADD COLUMN schedule_id TEXT;
    """,
    """
    ALTER TABLE conversations ADD COLUMN approval_mode TEXT NOT NULL DEFAULT 'full_auto'
        CHECK (approval_mode IN ('full_auto', 'ask_risky'));
    CREATE TABLE approvals (
        id TEXT PRIMARY KEY NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs(id),
        tool TEXT NOT NULL,
        category TEXT NOT NULL CHECK (category IN ('payment', 'send', 'delete', 'system_settings')),
        summary TEXT NOT NULL,
        target_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'allowed', 'denied', 'expired')),
        created_at TEXT NOT NULL,
        decided_at TEXT,
        decided_by_device INTEGER REFERENCES devices(id)
    );
    CREATE INDEX approvals_status_created ON approvals(status, created_at);
    CREATE INDEX approvals_run_status ON approvals(run_id, status);
    CREATE UNIQUE INDEX approval_once_pending ON approvals(run_id) WHERE status = 'pending';
    """,
    """
    ALTER TABLE devices ADD COLUMN kind TEXT NOT NULL DEFAULT 'local'
        CHECK (kind IN ('local', 'paired'));
    ALTER TABLE devices ADD COLUMN pending_until REAL;
    ALTER TABLE devices ADD COLUMN tailscale_login TEXT;
    """,
    # APNs pushes: nullable and default-less, so existing device rows stay valid.
    # Merge order: the pairing migration above landed first on the same table;
    # this one appends after it and after every shipped migration.
    """
    ALTER TABLE devices ADD COLUMN push_token TEXT;
    ALTER TABLE devices ADD COLUMN push_environment TEXT;
    """,
    """
    ALTER TABLE conversations ADD COLUMN title_kind TEXT NOT NULL DEFAULT 'literal'
        CHECK (title_kind IN ('literal', 'ideas', 'memory_tidy'));
    """,
    """
    CREATE TABLE problem_reports (
        id TEXT PRIMARY KEY NOT NULL,
        platform TEXT NOT NULL CHECK (platform IN ('ios', 'macos')),
        body_json TEXT NOT NULL,
        device_id INTEGER NOT NULL REFERENCES devices(id),
        engine_version TEXT NOT NULL,
        received_at TEXT NOT NULL,
        body_sha256 TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('open', 'closed')),
        closed_by TEXT CHECK (length(closed_by) <= 512),
        closed_at TEXT,
        screenshot_bytes INTEGER NOT NULL CHECK (screenshot_bytes BETWEEN 0 AND 4194304),
        has_screenshot INTEGER NOT NULL CHECK (has_screenshot = (screenshot_bytes > 0)),
        CHECK (status = 'open' OR has_screenshot = 0)
    );
    CREATE INDEX problem_reports_status_received ON problem_reports(status, received_at);
    CREATE TABLE problem_report_admissions (
        device_id INTEGER NOT NULL REFERENCES devices(id),
        received_at REAL NOT NULL
    );
    CREATE INDEX problem_report_admissions_device_window
        ON problem_report_admissions(device_id, received_at);
    CREATE INDEX problem_report_admissions_expiry ON problem_report_admissions(received_at);
    """,
    """
    ALTER TABLE runs ADD COLUMN chat_started INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE messages ADD COLUMN run_id TEXT REFERENCES runs(id);
    CREATE UNIQUE INDEX messages_run_role ON messages(run_id, role) WHERE run_id IS NOT NULL;
    CREATE INDEX runs_status_conversation ON runs(status, conversation_id);
    """,
    # A device name the owner set by renaming: startup must not overwrite it
    # with the Mac's ComputerName.
    """
    ALTER TABLE devices ADD COLUMN name_set_by_owner INTEGER NOT NULL DEFAULT 0
        CHECK (name_set_by_owner IN (0, 1));
    """,
    # Permission policy (docs/permissions.md): one singleton row holding the
    # revision counter and the seven category overrides, all Inherit at
    # first so existing approval modes keep deciding. Additive only; the
    # approvals table is rebuilt by the later enforcement task, not here.
    """
    CREATE TABLE permission_policy (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        revision INTEGER NOT NULL CHECK (revision >= 1),
        "web_browsing" TEXT NOT NULL
            CHECK ("web_browsing" IN ('inherit', 'allow', 'ask', 'block')),
        "desktop_control" TEXT NOT NULL
            CHECK ("desktop_control" IN ('inherit', 'allow', 'ask', 'block')),
        "memory" TEXT NOT NULL
            CHECK ("memory" IN ('inherit', 'allow', 'ask', 'block')),
        "payment" TEXT NOT NULL
            CHECK ("payment" IN ('inherit', 'allow', 'ask', 'block')),
        "send" TEXT NOT NULL
            CHECK ("send" IN ('inherit', 'allow', 'ask', 'block')),
        "delete" TEXT NOT NULL
            CHECK ("delete" IN ('inherit', 'allow', 'ask', 'block')),
        "system_settings" TEXT NOT NULL
            CHECK ("system_settings" IN ('inherit', 'allow', 'ask', 'block'))
    );
    INSERT INTO permission_policy (
        id, revision, "web_browsing", "desktop_control", "memory", "payment",
        "send", "delete", "system_settings"
    ) VALUES (1, 1, 'inherit', 'inherit', 'inherit', 'inherit', 'inherit',
        'inherit', 'inherit');
    """,
    # Permission enforcement (docs/permissions.md): an approval carries
    # every applicable category, so rebuild approvals with the widened
    # category CHECK and the category set. SQLite's documented rebuild
    # order: foreign_keys off (in migrate, outside the transaction),
    # create the new table, copy, drop the old, rename, recreate the
    # indexes, foreign_key_check before commit (also in migrate). Each
    # old row backfills as the one-element set of its category; ids,
    # status, timestamps and device decisions are copied unchanged.
    """
    CREATE TABLE approvals_new (
        id TEXT PRIMARY KEY NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs(id),
        tool TEXT NOT NULL,
        category TEXT NOT NULL CHECK (category IN (
            'web_browsing', 'desktop_control', 'memory', 'payment', 'send',
            'delete', 'system_settings'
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
        decided_by_device INTEGER REFERENCES devices(id)
    );
    INSERT INTO approvals_new (
        id, run_id, tool, category, categories_json, summary, target_json,
        status, created_at, decided_at, decided_by_device
    )
    SELECT id, run_id, tool, category, json_array(category), summary,
        target_json, status, created_at, decided_at, decided_by_device
    FROM approvals;
    DROP TABLE approvals;
    ALTER TABLE approvals_new RENAME TO approvals;
    CREATE INDEX approvals_status_created ON approvals(status, created_at);
    CREATE INDEX approvals_run_status ON approvals(run_id, status);
    CREATE UNIQUE INDEX approval_once_pending ON approvals(run_id) WHERE status = 'pending';
    """,
    # Device proof (docs/device-proof.md): a paired device enrolls one
    # P-256 public key at pairing, and a loosening consumes a single-use
    # challenge bound to that device. Additive only; existing rows keep
    # a NULL key and cannot loosen until they re-pair.
    """
    ALTER TABLE devices ADD COLUMN proof_public_key TEXT;
    CREATE TABLE policy_challenges (
        challenge_id TEXT PRIMARY KEY NOT NULL,
        device_id INTEGER NOT NULL REFERENCES devices(id),
        nonce TEXT NOT NULL,
        expires_at REAL NOT NULL,
        consumed_at REAL
    );
    CREATE INDEX policy_challenges_device_expires
        ON policy_challenges(device_id, expires_at);
    """,
    # Hot paths (task 183, umbrella 181): the indexes the chat list, the
    # message list, run history, terminal errors and activity events were
    # scanning whole tables for, plus the stored folded text search runs
    # instr() over instead of a Python function per message. Additive
    # only; migrate() backfills the folded columns in the same
    # transaction, because SQLite cannot casefold like Python.
    # MIGRATION GATE: t3 confirms with the owner before this merges.
    """
    ALTER TABLE conversations ADD COLUMN title_search TEXT;
    ALTER TABLE conversations ADD COLUMN title_search_tr TEXT;
    ALTER TABLE messages ADD COLUMN search_text TEXT;
    ALTER TABLE messages ADD COLUMN search_text_tr TEXT;
    CREATE INDEX messages_conversation_created
        ON messages(conversation_id, created_at, id);
    CREATE INDEX runs_conversation_created ON runs(conversation_id, created_at);
    CREATE INDEX run_events_run_id ON run_events(run_id, id);
    """,
    # Approval decisions record how they were decided (task 215): a
    # decision signed with the device proof, or one a bearer alone
    # made on a device with no proof key. Additive; old rows keep
    # NULL, which reads as "not recorded".
    """
    ALTER TABLE approvals ADD COLUMN decided_credential_kind TEXT
        CHECK (decided_credential_kind IN ('bearer', 'device_proof'));
    """,
    # Migration 17, after task 215's device-proof migration 16.
    # Schedule failure rule (task 228): failures in a row per schedule,
    # reset by a success or by switching the schedule on; at ten the
    # schedule switches itself off. Additive only; existing schedules
    # start at zero.
    """
    ALTER TABLE schedules ADD COLUMN consecutive_failures INTEGER NOT NULL DEFAULT 0
        CHECK (consecutive_failures >= 0);
    """,
    # Rich replies v1 (task 272): one JSON array of typed items per assistant
    # message, and the envelope version that array was written with.
    # Nullable and default-less, so every existing row stays a plain text
    # message. Number 18 by the team decision (215 = 16, 228 = 17, 272 = 18).
    """
    ALTER TABLE messages ADD COLUMN items_json TEXT;
    ALTER TABLE messages ADD COLUMN items_schema INTEGER;
    """,
    # Migration 19 (task 285), after task 272's migration 18: the system
    # prompt version a chat or scheduled run was built with
    # (maxd.agent.prompt_version.PROMPT_VERSION). Additive; older runs, and runs on
    # their own prompt (memory tidy, ideas), keep NULL.
    """
    ALTER TABLE runs ADD COLUMN prompt_version INTEGER CHECK (prompt_version >= 1);
    """,
    # Migration 20 (task 308, vault 3): metadata rows for vault entries
    # (docs/vault.md (a)). Values live only in the Keychain, reached
    # through the signed helper; this table never holds a value, a length,
    # or anything that names a Keychain item: `id` is the opaque
    # model-visible ref, `keychain_account` is a separate random account
    # mapped only here. Only passwords carry a host, in canonical form
    # (lowercase ASCII, no port, no scheme); cards bind to the merchant
    # at fill time and carry no host. A card row always carries its
    # last4; brand is NULL when the helper could not determine one.
    # Additive only.
    """
    CREATE TABLE vault_entries (
        id TEXT PRIMARY KEY NOT NULL,
        kind TEXT NOT NULL
            CHECK (kind IN ('password', 'card', 'address', 'personal_info')),
        label TEXT NOT NULL,
        host TEXT,
        username_hint TEXT,
        card_brand TEXT,
        card_last4 TEXT,
        source TEXT NOT NULL CHECK (source IN ('chrome', 'owner')),
        keychain_account TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        last_used_at TEXT,
        CHECK (id <> keychain_account),
        CHECK (
            (kind = 'password' AND host IS NOT NULL)
            OR (kind <> 'password' AND host IS NULL)
        ),
        CHECK (
            host IS NULL
            OR (
                host = lower(host)
                AND host NOT GLOB '*[^a-z0-9.-]*'
                AND substr(host, 1, 1) <> '.'
                AND substr(host, -1) <> '.'
                AND length(host) BETWEEN 1 AND 253
            )
        ),
        CHECK (username_hint IS NULL OR kind = 'password'),
        CHECK (
            card_brand IS NULL
            OR card_brand IN (
                'visa', 'mastercard', 'amex', 'discover', 'jcb',
                'diners', 'unionpay', 'maestro', 'mir', 'troy'
            )
        ),
        CHECK (
            (kind = 'card' AND card_last4 IS NOT NULL)
            OR (kind <> 'card' AND card_brand IS NULL AND card_last4 IS NULL)
        ),
        CHECK (
            card_last4 IS NULL
            OR (length(card_last4) = 4 AND card_last4 NOT GLOB '*[^0-9]*')
        )
    );
    CREATE INDEX vault_entries_host_kind ON vault_entries(host, kind);
    CREATE UNIQUE INDEX vault_entries_password_login
        ON vault_entries(host, COALESCE(username_hint, ''))
        WHERE kind = 'password';
    """,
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
    # Migration 30 (task 333): the once-only resume claim for a cut-off
    # run. One row per original run, ever, shared by the owner's manual
    # resume and the automatic scheduled retry; the note stored with the
    # claim briefs the resumed run when it starts, and due_at is when a
    # claimed scheduled retry fires; skipped says why a claimed retry
    # created no run (the chat moved on before it fired). Additive only.
    # Renumbered 30 at the merge after the scheduler hold took 29 on main.
    """
    CREATE TABLE run_resumes (
        original_run_id TEXT PRIMARY KEY REFERENCES runs(id),
        new_run_id TEXT UNIQUE REFERENCES runs(id),
        kind TEXT NOT NULL CHECK (kind IN ('manual', 'scheduled_retry')),
        note TEXT NOT NULL,
        due_at TEXT,
        created_at TEXT NOT NULL,
        skipped TEXT CHECK (skipped IN ('chat_moved_on'))
    );
    """,
    # Migration 31 (task 236): owner-reviewed skill proposals and revisions.
    SKILLS_SCHEMA,
    # Migration 32 (task 543): the history behind keyed MEMORY.md entries.
    # One row per applied op (and one text-less row per owner save), first
    # pending, then committed once the atomic file replace it describes has
    # landed; the before/after file hashes let a later reconcile tell a
    # crash before the replace from one after it, chain included. A forget
    # leaves a tombstone row (one per forget, never overwritten; a lift
    # adds an 'undo' row) keyed by the entry key's hash, with the
    # forgotten text's hash so the same fact cannot return under a
    # different key on older evidence. A forget whose text another live
    # entry still holds is key_only: it blanks and scrubs by its key
    # alone (task 543). Additive only.
    """
    CREATE TABLE memory_changes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        batch_id TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('pending', 'committed')),
        actor TEXT NOT NULL,
        op TEXT NOT NULL,
        key_hash TEXT NOT NULL,
        section TEXT,
        section_before TEXT,
        before_text TEXT,
        after_text TEXT,
        source TEXT,
        reason TEXT,
        evidence_at TEXT,
        file_before_sha256 TEXT NOT NULL,
        file_after_sha256 TEXT NOT NULL,
        created_at TEXT NOT NULL,
        committed_at TEXT
    );
    CREATE INDEX memory_changes_state ON memory_changes(state, id);
    CREATE INDEX memory_changes_key ON memory_changes(key_hash, id);
    CREATE TABLE memory_tombstones (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        key_hash TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('forget', 'undo')),
        text_hash TEXT,
        key_only INTEGER NOT NULL DEFAULT 0 CHECK (key_only IN (0, 1)),
        state TEXT NOT NULL CHECK (state IN ('pending', 'committed')),
        batch_id TEXT NOT NULL,
        forgotten_at TEXT NOT NULL
    );
    CREATE INDEX memory_tombstones_key ON memory_tombstones(key_hash, id);
    """,
    # Task 331: a picture Max drew for a reply. The run that
    # drew it is named on its attachment row, and the run's reply claims
    # every row it drew in the same transaction that writes the reply. A
    # device can never claim a row a run drew. Nullable: every upload, old
    # or new, reads as drawn by no run. Additive only.
    """
    ALTER TABLE attachments ADD COLUMN run_id TEXT;
    CREATE INDEX attachments_drawn ON attachments(run_id) WHERE run_id IS NOT NULL;
    """,
    # Task 539: the activity tab lists runs, not chats.
    # Each finished run stores the title, one-line outcome and narrative
    # written when it ended, so the tab never recomputes them on read.
    # Nullable and default-less; older runs keep NULL and the apps fall
    # back to the prompt-derived row they already know.
    """
    ALTER TABLE runs ADD COLUMN activity_title TEXT;
    ALTER TABLE runs ADD COLUMN activity_outcome TEXT;
    ALTER TABLE runs ADD COLUMN activity_narrative TEXT;
    """,
    # Task 452: IDs for completed browser downloads and Max-produced outputs.
    # Placed after main's entries at the merge. Additive only.
    """
    CREATE TABLE run_artifacts (
        id TEXT PRIMARY KEY NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN ('downloads', 'outputs')),
        name TEXT NOT NULL,
        identity TEXT NOT NULL
    );
    CREATE INDEX run_artifacts_run_id ON run_artifacts(run_id);
    """,
    # Learning from quiet chats with a reflection pass: a conversation
    # carries the watermark its owner messages have been reflected up
    # to, as a (memory_reflected_at, memory_reflected_message_id)
    # pair naming the newest examined message. Every comparison is on
    # the pair, never the timestamp alone, so a message sharing the
    # watermark's timestamp but sorting after its id (deferred by a
    # selection cap) is examined by a later pass, never skipped. The
    # pair contract every later slice must follow: a NULL id counts
    # as before every message at that stamp only as
    # COALESCE(<id>, '') -- a raw SQLite row-value comparison with a
    # NULL id yields NULL, not a match -- so each nullable id in a
    # pair comparison (the watermark, the failure watermark, the
    # examined-through target) is coalesced to '' first, and pair
    # equality uses IS (NULL IS NULL), never =. Selection must order
    # by (created_at, id) and advance the watermark to the last
    # examined message in that order (a prefix advance): message ids
    # are uuid4, so id order within a stamp is a total order, not
    # insertion order, and only that prefix advance guarantees a
    # capped selection's remainder sorts after the new watermark.
    # Backfilled to the newest message by (created_at, id), or the
    # conversation's creation stamp with no id when it has none, so
    # no conversation that predates this migration is reflected. The
    # failure table
    # counts consecutive failed passes per conversation against the
    # watermark pair they failed on, so the watermark can advance
    # after two failures and a moved watermark starts a fresh count;
    # the days table counts passes per local day, so the daily cap
    # survives a restart. A reflection run has
    # no conversation, so runs is rebuilt with a nullable
    # conversation_id (foreign_keys off in migrate, as for approvals
    # above), preserving every column and rowid (run_resume and the
    # chat queue order by relative rowid), both runs indexes and the
    # retired-skill-body trigger the drop would otherwise take with
    # it. runs.kind is the persisted discriminator (never a NULL
    # conversation_id): existing rows backfill from what the store
    # knows -- a schedule_id means scheduled, the engine
    # conversation's title_kind names tidy and ideas (text_job)
    # runs, any other engine conversation is a private text job,
    # and everything else is chat. The memory review pass shares
    # the reflection pass's single-flight slot and kind value set,
    # so its kind is admitted now rather than rebuilding runs again
    # when it lands. The failure row also stores examined_through and
    # its message id, the failed selection's advance target as a pair,
    # so the watermark can move after two failures even across a
    # restart without losing the same-timestamp ordering.
    """
    ALTER TABLE conversations ADD COLUMN memory_reflected_at TEXT;
    ALTER TABLE conversations ADD COLUMN memory_reflected_message_id TEXT;
    UPDATE conversations SET
        memory_reflected_at = COALESCE(
            (SELECT m.created_at FROM messages m
                WHERE m.conversation_id = conversations.id
                ORDER BY m.created_at DESC, m.id DESC LIMIT 1),
            conversations.created_at
        ),
        memory_reflected_message_id = (
            SELECT m.id FROM messages m
                WHERE m.conversation_id = conversations.id
                ORDER BY m.created_at DESC, m.id DESC LIMIT 1
        );
    CREATE TABLE memory_reflection_failures (
        conversation_id TEXT PRIMARY KEY NOT NULL
            REFERENCES conversations(id) ON DELETE CASCADE,
        watermark TEXT,
        watermark_message_id TEXT,
        examined_through TEXT,
        examined_through_message_id TEXT,
        failures INTEGER NOT NULL DEFAULT 0 CHECK (failures >= 0),
        last_failed_at TEXT NOT NULL
    );
    CREATE TABLE memory_reflection_days (
        day TEXT PRIMARY KEY NOT NULL,
        passes INTEGER NOT NULL DEFAULT 0 CHECK (passes >= 0),
        updated_at TEXT NOT NULL
    );
    CREATE TABLE runs_new (
        id TEXT PRIMARY KEY,
        conversation_id TEXT REFERENCES conversations(id),
        status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        finished_at TEXT,
        approval_mode TEXT NOT NULL DEFAULT 'full_auto'
            CHECK (approval_mode IN ('full_auto', 'ask_risky')),
        provider TEXT,
        schedule_id TEXT,
        chat_started INTEGER NOT NULL DEFAULT 0,
        prompt_version INTEGER CHECK (prompt_version >= 1),
        steered_into TEXT REFERENCES runs_new(id),
        activity_title TEXT,
        activity_outcome TEXT,
        activity_narrative TEXT,
        kind TEXT NOT NULL DEFAULT 'chat' CHECK (kind IN (
            'chat', 'scheduled', 'tidy', 'text_job',
            'memory_reflection', 'memory_review'
        ))
    );
    INSERT INTO runs_new (
        rowid, id, conversation_id, status, created_at, finished_at, approval_mode,
        provider, schedule_id, chat_started, prompt_version, steered_into,
        activity_title, activity_outcome, activity_narrative, kind
    )
    SELECT runs.rowid, runs.id, runs.conversation_id, runs.status, runs.created_at,
        runs.finished_at, runs.approval_mode, runs.provider, runs.schedule_id,
        runs.chat_started, runs.prompt_version, runs.steered_into,
        runs.activity_title, runs.activity_outcome, runs.activity_narrative,
        CASE
            WHEN runs.schedule_id IS NOT NULL THEN 'scheduled'
            WHEN c.title_kind = 'memory_tidy' THEN 'tidy'
            WHEN c.title_kind = 'ideas' THEN 'text_job'
            WHEN c.kind = 'engine' THEN 'text_job'
            ELSE 'chat'
        END
    FROM runs LEFT JOIN conversations c ON c.id = runs.conversation_id;
    DROP TABLE runs;
    ALTER TABLE runs_new RENAME TO runs;
    CREATE INDEX runs_status_conversation ON runs(status, conversation_id);
    CREATE INDEX runs_conversation_created ON runs(conversation_id, created_at);
    CREATE TRIGGER skill_release_retired_body
    AFTER UPDATE OF status ON runs
    WHEN OLD.status IN ('queued', 'running') AND NEW.status NOT IN ('queued', 'running')
         AND EXISTS (SELECT 1 FROM skill_invocations WHERE run_id = NEW.id)
    BEGIN
        DELETE FROM skill_revisions
        WHERE (skill_id, revision) = (
            SELECT skill_id, revision FROM skill_invocations WHERE run_id = NEW.id
        )
        AND EXISTS (
            SELECT 1 FROM saved_skills
            WHERE id = skill_revisions.skill_id AND retired_at IS NOT NULL
        )
        AND NOT EXISTS (
            SELECT 1 FROM skill_invocations i JOIN runs r ON r.id = i.run_id
            WHERE i.skill_id = skill_revisions.skill_id AND i.revision = skill_revisions.revision
                AND r.status IN ('queued', 'running')
        );
    END;
    """,
)
