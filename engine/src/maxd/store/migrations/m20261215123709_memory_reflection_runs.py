"""Task 544: Learning from quiet chats with a reflection pass: a conversation
carries the watermark its owner messages have been reflected up
to, as a (memory_reflected_at, memory_reflected_message_id)
pair naming the newest examined message. Every comparison is on
the pair, never the timestamp alone, so a message sharing the
watermark's timestamp but sorting after its id (deferred by a
selection cap) is examined by a later pass, never skipped. The
pair contract every later slice must follow: a NULL id counts
as before every message at that stamp only as
COALESCE(<id>, '') -- a raw SQLite row-value comparison with a
NULL id yields NULL, not a match -- so each nullable id in a
pair comparison (the watermark, the failure watermark, the
examined-through target) is coalesced to '' first, and pair
equality uses IS (NULL IS NULL), never =. Selection must order
by (created_at, id) and advance the watermark to the last
examined message in that order (a prefix advance): message ids
are uuid4, so id order within a stamp is a total order, not
insertion order, and only that prefix advance guarantees a
capped selection's remainder sorts after the new watermark.
Backfilled to the newest message by (created_at, id), or the
conversation's creation stamp with no id when it has none, so
no conversation that predates this migration is reflected. The
failure table
counts consecutive failed passes per conversation against the
watermark pair they failed on, so the watermark can advance
after two failures and a moved watermark starts a fresh count;
the days table counts passes per local day, so the daily cap
survives a restart. A reflection run has
no conversation, so runs is rebuilt with a nullable
conversation_id (foreign_keys off in migrate, as for approvals
above), preserving every column and rowid (run_resume and the
chat queue order by relative rowid), both runs indexes and the
retired-skill-body trigger the drop would otherwise take with
it. runs.kind is the persisted discriminator (never a NULL
conversation_id): existing rows backfill from what the store
knows -- a schedule_id or a feed Generate run (runs.feed, kept
across the rebuild) means scheduled, the engine
conversation's title_kind names tidy and ideas (text_job)
runs, any other engine conversation is a private text job,
and everything else is chat. The memory review pass shares
the reflection pass's single-flight slot and kind value set,
so its kind is admitted now rather than rebuilding runs again
when it lands. The failure row also stores examined_through and
its message id, the failed selection's advance target as a pair,
so the watermark can move after two failures even across a
restart without losing the same-timestamp ordering.
"""

SQL = """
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
    feed INTEGER NOT NULL DEFAULT 0 CHECK (feed IN (0, 1)),
    kind TEXT NOT NULL DEFAULT 'chat' CHECK (kind IN (
        'chat', 'scheduled', 'tidy', 'text_job',
        'memory_reflection', 'memory_review'
    ))
);
INSERT INTO runs_new (
    rowid, id, conversation_id, status, created_at, finished_at, approval_mode,
    provider, schedule_id, chat_started, prompt_version, steered_into,
    activity_title, activity_outcome, activity_narrative, feed, kind
)
SELECT runs.rowid, runs.id, runs.conversation_id, runs.status, runs.created_at,
    runs.finished_at, runs.approval_mode, runs.provider, runs.schedule_id,
    runs.chat_started, runs.prompt_version, runs.steered_into,
    runs.activity_title, runs.activity_outcome, runs.activity_narrative, runs.feed,
    CASE
        WHEN runs.schedule_id IS NOT NULL OR runs.feed = 1 THEN 'scheduled'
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
"""
