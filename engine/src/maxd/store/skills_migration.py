"""Additive migration (task 236): owner-reviewed skills and durable invocation references."""

SKILLS_SCHEMA = """
CREATE TABLE saved_skills (
    id TEXT PRIMARY KEY NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    revision INTEGER NOT NULL CHECK (revision >= 1),
    retired_at REAL
);
CREATE TABLE skill_revisions (
    skill_id TEXT NOT NULL REFERENCES saved_skills(id),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    title TEXT NOT NULL,
    instructions TEXT NOT NULL,
    PRIMARY KEY (skill_id, revision)
);
CREATE TABLE skill_proposals (
    id TEXT PRIMARY KEY NOT NULL,
    run_id TEXT NOT NULL UNIQUE REFERENCES runs(id) ON DELETE CASCADE,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    slug TEXT,
    title TEXT,
    instructions TEXT,
    digest TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'declined', 'expired')),
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    decided_at REAL,
    skill_id TEXT REFERENCES saved_skills(id),
    CHECK (
        (status IN ('pending', 'approved') AND slug IS NOT NULL AND title IS NOT NULL
            AND instructions IS NOT NULL)
        OR (status IN ('declined', 'expired') AND slug IS NULL AND title IS NULL
            AND instructions IS NULL)
    ),
    CHECK ((status = 'approved') = (skill_id IS NOT NULL)),
    CHECK ((status = 'pending') = (decided_at IS NULL))
);
CREATE INDEX skill_proposals_pending_expiry ON skill_proposals(expires_at)
    WHERE status = 'pending';
CREATE INDEX skill_proposals_conversation ON skill_proposals(conversation_id);
-- Keep replay identity even when a retired revision's body no longer exists.
CREATE TABLE skill_invocations (
    run_id TEXT PRIMARY KEY NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    skill_id TEXT NOT NULL REFERENCES saved_skills(id),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    request_digest TEXT NOT NULL
);
CREATE INDEX skill_invocations_revision ON skill_invocations(skill_id, revision);
-- Every path ending a run (including recovery) releases its retired body.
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
        SELECT 1 FROM saved_skills WHERE id = skill_revisions.skill_id AND retired_at IS NOT NULL
    )
    AND NOT EXISTS (
        SELECT 1 FROM skill_invocations i JOIN runs r ON r.id = i.run_id
        WHERE i.skill_id = skill_revisions.skill_id AND i.revision = skill_revisions.revision
            AND r.status IN ('queued', 'running')
    );
END;
"""
