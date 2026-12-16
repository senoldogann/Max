-- user_version 68
-- index approval_once_pending on approvals
CREATE UNIQUE INDEX approval_once_pending ON approvals(run_id) WHERE status = 'pending';

-- index approvals_run_status on approvals
CREATE INDEX approvals_run_status ON approvals(run_id, status);

-- index approvals_status_created on approvals
CREATE INDEX approvals_status_created ON approvals(status, created_at);

-- index attachment_admissions_device_window on attachment_admissions
CREATE INDEX attachment_admissions_device_window
        ON attachment_admissions(device_id, received_at);

-- index attachment_admissions_expiry on attachment_admissions
CREATE INDEX attachment_admissions_expiry ON attachment_admissions(received_at);

-- index attachments_conversation on attachments
CREATE INDEX attachments_conversation ON attachments(conversation_id);

-- index attachments_drawn on attachments
CREATE INDEX attachments_drawn ON attachments(run_id) WHERE run_id IS NOT NULL;

-- index attachments_message on attachments
CREATE INDEX attachments_message ON attachments(message_id);

-- index attachments_unclaimed_created on attachments
CREATE INDEX attachments_unclaimed_created
    ON attachments(created_at) WHERE message_id IS NULL;

-- index chrome_history_last_visited on chrome_history
CREATE INDEX chrome_history_last_visited ON chrome_history (last_visited_at DESC);

-- index conversations_kind_title_kind on conversations
CREATE INDEX conversations_kind_title_kind
        ON conversations(kind, title_kind, created_at, id);

-- index goals_parent_id on goals
CREATE INDEX goals_parent_id ON goals(parent_id);

-- index idea_pushes_pending on idea_pushes
CREATE INDEX idea_pushes_pending ON idea_pushes(admitted_at, idea_id) WHERE state = 'pending';

-- index mail_draft_replies_draft on mail_draft_replies
CREATE INDEX mail_draft_replies_draft ON mail_draft_replies(draft_id);

-- index mail_drafts_created on mail_drafts
CREATE INDEX mail_drafts_created ON mail_drafts(created_at);

-- index media_fetched on media
CREATE INDEX media_fetched ON media(fetched_at);

-- index memory_changes_key on memory_changes
CREATE INDEX memory_changes_key ON memory_changes(key_hash, id);

-- index memory_changes_state on memory_changes
CREATE INDEX memory_changes_state ON memory_changes(state, id);

-- index memory_reflection_captures_chat on memory_reflection_captures
CREATE INDEX memory_reflection_captures_chat
    ON memory_reflection_captures(conversation_id, id);

-- index memory_tombstones_key on memory_tombstones
CREATE INDEX memory_tombstones_key ON memory_tombstones(key_hash, id);

-- index message_drafts_conversation on message_drafts
CREATE INDEX message_drafts_conversation ON message_drafts(conversation_id);

-- index messages_conversation_created on messages
CREATE INDEX messages_conversation_created
    ON messages(conversation_id, created_at, id);

-- index messages_run_role on messages
CREATE UNIQUE INDEX messages_run_role ON messages(run_id, role) WHERE run_id IS NOT NULL;

-- index policy_challenges_device_expires on policy_challenges
CREATE INDEX policy_challenges_device_expires
        ON policy_challenges(device_id, expires_at);

-- index problem_report_admissions_device_window on problem_report_admissions
CREATE INDEX problem_report_admissions_device_window
        ON problem_report_admissions(device_id, received_at);

-- index problem_report_admissions_expiry on problem_report_admissions
CREATE INDEX problem_report_admissions_expiry ON problem_report_admissions(received_at);

-- index problem_reports_status_received on problem_reports
CREATE INDEX problem_reports_status_received ON problem_reports(status, received_at);

-- index run_artifacts_run_id on run_artifacts
CREATE INDEX run_artifacts_run_id ON run_artifacts(run_id);

-- index run_events_run_id on run_events
CREATE INDEX run_events_run_id ON run_events(run_id, id);

-- index runs_conversation_created on runs
CREATE INDEX runs_conversation_created ON runs(conversation_id, created_at);

-- index runs_status_conversation on runs
CREATE INDEX runs_status_conversation ON runs(status, conversation_id);

-- index schedules_created_by on schedules
CREATE INDEX schedules_created_by ON schedules(created_by);

-- index schedules_goal_id on schedules
CREATE INDEX schedules_goal_id ON schedules(goal_id);

-- index secret_request_once_pending on secret_requests
CREATE UNIQUE INDEX secret_request_once_pending
        ON secret_requests(run_id) WHERE status = 'pending';

-- index secret_requests_status_created on secret_requests
CREATE INDEX secret_requests_status_created
        ON secret_requests(status, created_at);

-- index skill_invocations_revision on skill_invocations
CREATE INDEX skill_invocations_revision ON skill_invocations(skill_id, revision);

-- index skill_proposals_conversation on skill_proposals
CREATE INDEX skill_proposals_conversation ON skill_proposals(conversation_id);

-- index skill_proposals_pending_expiry on skill_proposals
CREATE INDEX skill_proposals_pending_expiry ON skill_proposals(expires_at)
    WHERE status = 'pending';

-- index sqlite_autoindex_approvals_1 on approvals
-- (implicit);

-- index sqlite_autoindex_attachments_1 on attachments
-- (implicit);

-- index sqlite_autoindex_conversations_1 on conversations
-- (implicit);

-- index sqlite_autoindex_devices_1 on devices
-- (implicit);

-- index sqlite_autoindex_goals_1 on goals
-- (implicit);

-- index sqlite_autoindex_idea_pushes_1 on idea_pushes
-- (implicit);

-- index sqlite_autoindex_idea_pushes_2 on idea_pushes
-- (implicit);

-- index sqlite_autoindex_live_activities_1 on live_activities
-- (implicit);

-- index sqlite_autoindex_mail_draft_replies_1 on mail_draft_replies
-- (implicit);

-- index sqlite_autoindex_mail_drafts_1 on mail_drafts
-- (implicit);

-- index sqlite_autoindex_mail_drafts_2 on mail_drafts
-- (implicit);

-- index sqlite_autoindex_media_1 on media
-- (implicit);

-- index sqlite_autoindex_media_2 on media
-- (implicit);

-- index sqlite_autoindex_media_3 on media
-- (implicit);

-- index sqlite_autoindex_memory_reflection_days_1 on memory_reflection_days
-- (implicit);

-- index sqlite_autoindex_memory_reflection_failures_1 on memory_reflection_failures
-- (implicit);

-- index sqlite_autoindex_memory_review_days_1 on memory_review_days
-- (implicit);

-- index sqlite_autoindex_message_drafts_1 on message_drafts
-- (implicit);

-- index sqlite_autoindex_messages_1 on messages
-- (implicit);

-- index sqlite_autoindex_permission_site_rules_1 on permission_site_rules
-- (implicit);

-- index sqlite_autoindex_policy_challenges_1 on policy_challenges
-- (implicit);

-- index sqlite_autoindex_problem_reports_1 on problem_reports
-- (implicit);

-- index sqlite_autoindex_push_preferences_1 on push_preferences
-- (implicit);

-- index sqlite_autoindex_run_artifacts_1 on run_artifacts
-- (implicit);

-- index sqlite_autoindex_run_resumes_1 on run_resumes
-- (implicit);

-- index sqlite_autoindex_run_resumes_2 on run_resumes
-- (implicit);

-- index sqlite_autoindex_runs_1 on runs
-- (implicit);

-- index sqlite_autoindex_saved_skills_1 on saved_skills
-- (implicit);

-- index sqlite_autoindex_saved_skills_2 on saved_skills
-- (implicit);

-- index sqlite_autoindex_schedules_1 on schedules
-- (implicit);

-- index sqlite_autoindex_secret_requests_1 on secret_requests
-- (implicit);

-- index sqlite_autoindex_skill_invocations_1 on skill_invocations
-- (implicit);

-- index sqlite_autoindex_skill_proposals_1 on skill_proposals
-- (implicit);

-- index sqlite_autoindex_skill_proposals_2 on skill_proposals
-- (implicit);

-- index sqlite_autoindex_skill_revisions_1 on skill_revisions
-- (implicit);

-- index sqlite_autoindex_vault_entries_1 on vault_entries
-- (implicit);

-- index sqlite_autoindex_vault_entries_2 on vault_entries
-- (implicit);

-- index sqlite_autoindex_vault_pending_ops_1 on vault_pending_ops
-- (implicit);

-- index tainted_files_inode on tainted_files
CREATE INDEX tainted_files_inode ON tainted_files(inode);

-- index vault_entries_host_kind on vault_entries
CREATE INDEX vault_entries_host_kind ON vault_entries(host, kind);

-- index vault_entries_password_login on vault_entries
CREATE UNIQUE INDEX vault_entries_password_login
        ON vault_entries(host, COALESCE(username_hint, ''))
        WHERE kind = 'password';

-- table approvals on approvals
CREATE TABLE "approvals" (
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

-- table attachment_admissions on attachment_admissions
CREATE TABLE attachment_admissions (
        device_id INTEGER NOT NULL REFERENCES devices(id),
        received_at REAL NOT NULL
    );

-- table attachments on attachments
CREATE TABLE "attachments" (
    id TEXT PRIMARY KEY NOT NULL,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    message_id TEXT REFERENCES messages(id),
    kind TEXT NOT NULL CHECK (kind IN ('image', 'pdf', 'text', 'video')),
    name TEXT NOT NULL,
    media_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL CHECK (byte_size BETWEEN 1 AND 209715200),
    sha256 TEXT NOT NULL,
    width INTEGER CHECK (width IS NULL OR width > 0),
    height INTEGER CHECK (height IS NULL OR height > 0),
    page_count INTEGER CHECK (page_count IS NULL OR page_count > 0),
    created_at TEXT NOT NULL,
    run_id TEXT, claim_position INTEGER
    CHECK (claim_position IS NULL OR claim_position >= 0),
    CHECK ((kind = 'image') = (width IS NOT NULL)),
    CHECK ((kind = 'image') = (height IS NOT NULL)),
    CHECK ((kind = 'pdf') = (page_count IS NOT NULL))
);

-- table chrome_history on chrome_history
CREATE TABLE chrome_history (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    last_visited_at TEXT NOT NULL,
    visit_count INTEGER NOT NULL,
    imported_at TEXT NOT NULL,
    source_profile TEXT NOT NULL
);

-- table chrome_history_consent on chrome_history_consent
CREATE TABLE chrome_history_consent (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    updated_at TEXT NOT NULL
);

-- table conversations on conversations
CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        title TEXT,
        created_at TEXT NOT NULL
    , approval_mode TEXT NOT NULL DEFAULT 'full_auto'
        CHECK (approval_mode IN ('full_auto', 'ask_risky')), title_kind TEXT NOT NULL DEFAULT 'literal'
        CHECK (title_kind IN ('literal', 'ideas', 'memory_tidy')), title_search TEXT, title_search_tr TEXT, kind TEXT NOT NULL DEFAULT 'chat'
        CHECK (kind IN ('chat', 'schedule', 'engine')), history_summary TEXT, history_summary_through TEXT, tainted INTEGER NOT NULL DEFAULT 0
        CHECK (tainted IN (0, 1)), memory_reflected_at TEXT, memory_reflected_message_id TEXT, pinned INTEGER NOT NULL DEFAULT 0
        CHECK (pinned IN (0, 1)));

-- table devices on devices
CREATE TABLE devices (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        token_hash TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        revoked_at TEXT
    , kind TEXT NOT NULL DEFAULT 'local'
        CHECK (kind IN ('local', 'paired')), pending_until REAL, tailscale_login TEXT, push_token TEXT, push_environment TEXT, name_set_by_owner INTEGER NOT NULL DEFAULT 0
        CHECK (name_set_by_owner IN (0, 1)), proof_public_key TEXT, live_activity_start_token TEXT, live_activity_environment TEXT);

-- table feed_state on feed_state
CREATE TABLE feed_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    prompt TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- table goals on goals
CREATE TABLE goals (
        id TEXT PRIMARY KEY NOT NULL,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('tracking', 'active', 'done')),
        progress_note TEXT NOT NULL,
        created_at TEXT NOT NULL
    , parent_id TEXT REFERENCES goals(id) ON DELETE RESTRICT
        CHECK (parent_id IS NULL OR parent_id <> id), previous_status TEXT
        CHECK (previous_status IN ('tracking', 'active')));

-- table idea_push_settings on idea_push_settings
CREATE TABLE idea_push_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER CHECK (enabled IN (0, 1)),
    responded_at TEXT,
    unanswered_at TEXT
);

-- table idea_pushes on idea_pushes
CREATE TABLE idea_pushes (
    idea_id TEXT PRIMARY KEY NOT NULL,
    idea_ids TEXT NOT NULL CHECK (json_valid(idea_ids)),
    kind TEXT NOT NULL CHECK (kind = 'idea'),
    admitted_at TEXT NOT NULL,
    delivery_day TEXT UNIQUE,
    state TEXT NOT NULL CHECK (state IN ('pending', 'sending', 'skipped',
                                        'accepted', 'failed', 'unknown')),
    apns_status INTEGER CHECK (apns_status BETWEEN 100 AND 599),
    reason TEXT NOT NULL CHECK (reason IN ('new', 'quiet_hours', 'zone_unavailable',
        'apns_off', 'idea_gone', 'daily_limit', 'claimed', 'accepted', 'failed', 'unknown'))
, claimed_at TEXT, accepted_at TEXT);

-- table keyed_migrations on keyed_migrations
CREATE TABLE keyed_migrations (id TEXT PRIMARY KEY NOT NULL) WITHOUT ROWID;

-- table live_activities on live_activities
CREATE TABLE live_activities (
    device_id INTEGER NOT NULL REFERENCES devices(id),
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    update_token TEXT NOT NULL,
    environment TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (device_id, run_id)
);

-- table mail_draft_replies on mail_draft_replies
CREATE TABLE mail_draft_replies (
        reply_message_id TEXT PRIMARY KEY NOT NULL,
        draft_id TEXT NOT NULL REFERENCES mail_drafts(id),
        created_at TEXT NOT NULL
    );

-- table mail_drafts on mail_drafts
CREATE TABLE mail_drafts (
        id TEXT PRIMARY KEY NOT NULL,
        conversation_id TEXT NOT NULL REFERENCES conversations(id),
        run_id TEXT NOT NULL REFERENCES runs(id),
        message_id TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL
    );

-- table mail_reply_mark on mail_reply_mark
CREATE TABLE mail_reply_mark (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        last_sweep_at TEXT NOT NULL
    );

-- table media on media
CREATE TABLE media (
    id TEXT PRIMARY KEY,
    url_hash TEXT NOT NULL UNIQUE,
    file TEXT NOT NULL UNIQUE,
    media_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL CHECK (byte_size > 0),
    sha256 TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

-- table memory_changes on memory_changes
CREATE TABLE "memory_changes" (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'committed', 'proposed')),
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
    committed_at TEXT,
    conversation_id TEXT REFERENCES conversations(id) ON DELETE CASCADE,
    entry_key TEXT,
    why TEXT,
    quote TEXT
);

-- table memory_reflection_captures on memory_reflection_captures
CREATE TABLE memory_reflection_captures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL
        REFERENCES conversations(id) ON DELETE CASCADE,
    batch_id TEXT NOT NULL,
    proposed INTEGER NOT NULL CHECK (proposed >= 0),
    accepted INTEGER NOT NULL CHECK (accepted >= 0 AND accepted <= proposed),
    created_at TEXT NOT NULL
);

-- table memory_reflection_days on memory_reflection_days
CREATE TABLE memory_reflection_days (
    day TEXT PRIMARY KEY NOT NULL,
    passes INTEGER NOT NULL DEFAULT 0 CHECK (passes >= 0),
    updated_at TEXT NOT NULL
);

-- table memory_reflection_failures on memory_reflection_failures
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

-- table memory_review_days on memory_review_days
CREATE TABLE memory_review_days (
    day TEXT PRIMARY KEY NOT NULL,
    passes INTEGER NOT NULL DEFAULT 0 CHECK (passes >= 0),
    updated_at TEXT NOT NULL
);

-- table memory_review_state on memory_review_state
CREATE TABLE memory_review_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_finished_at TEXT,
    loose_fingerprint TEXT
);

-- table memory_tombstones on memory_tombstones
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

-- table message_drafts on message_drafts
CREATE TABLE "message_drafts" (
        id TEXT PRIMARY KEY NOT NULL,
        conversation_id TEXT NOT NULL REFERENCES conversations(id),
        run_id TEXT NOT NULL REFERENCES runs(id),
        recipient TEXT NOT NULL,
        text TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'sent', 'discarded', 'sending', 'delivery_unknown')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        claim TEXT CHECK ((status = 'sending') = (claim IS NOT NULL))
    );

-- table messages on messages
CREATE TABLE "messages" (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    run_id TEXT REFERENCES runs(id),
    search_text TEXT,
    search_text_tr TEXT,
    items_json TEXT,
    items_schema INTEGER,
    kind TEXT CHECK (kind IS NULL OR kind = 'scheduled_event'),
    tool_digest TEXT,
    reply_to_message_id TEXT,
    reply_to_item_id TEXT,
    reply_to_option_id TEXT,
    origin TEXT CHECK (origin IS NULL OR origin = 'idea'), location_json TEXT, source TEXT CHECK (
        source IS NULL
        OR source IN ('composer', 'dictation', 'voice', 'intent', 'share')
    ),
    CONSTRAINT reply_item_requires_message
        CHECK (reply_to_item_id IS NULL OR reply_to_message_id IS NOT NULL)
);

-- table permission_policy on permission_policy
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
    , "run_commands" TEXT NOT NULL DEFAULT 'inherit'
        CHECK ("run_commands" IN ('inherit', 'allow', 'ask', 'block')), never_ask INTEGER NOT NULL DEFAULT 0
        CHECK (never_ask IN (0, 1)));

-- table permission_site_rules on permission_site_rules
CREATE TABLE permission_site_rules (
    category TEXT NOT NULL CHECK (category = 'web_browsing'),
    scheme TEXT NOT NULL CHECK (scheme IN ('http', 'https')),
    host TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (category, scheme, host)
);

-- table policy_challenges on policy_challenges
CREATE TABLE policy_challenges (
        challenge_id TEXT PRIMARY KEY NOT NULL,
        device_id INTEGER NOT NULL REFERENCES devices(id),
        nonce TEXT NOT NULL,
        expires_at REAL NOT NULL,
        consumed_at REAL
    );

-- table problem_report_admissions on problem_report_admissions
CREATE TABLE problem_report_admissions (
        device_id INTEGER NOT NULL REFERENCES devices(id),
        received_at REAL NOT NULL
    );

-- table problem_reports on problem_reports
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

-- table push_preferences on push_preferences
CREATE TABLE push_preferences (
    kind TEXT PRIMARY KEY NOT NULL
        CHECK (kind IN ('approval', 'finished', 'blocked', 'question')),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    updated_at TEXT NOT NULL
);

-- table run_artifacts on run_artifacts
CREATE TABLE run_artifacts (
        id TEXT PRIMARY KEY NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN ('downloads', 'outputs')),
        name TEXT NOT NULL,
        identity TEXT NOT NULL
    );

-- table run_events on run_events
CREATE TABLE run_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL REFERENCES runs(id),
        type TEXT NOT NULL,
        data TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

-- table run_resumes on run_resumes
CREATE TABLE "run_resumes" (
        original_run_id TEXT PRIMARY KEY REFERENCES runs(id),
        new_run_id TEXT UNIQUE REFERENCES runs(id),
        kind TEXT NOT NULL CHECK (kind IN ('manual', 'scheduled_retry')),
        note TEXT NOT NULL,
        due_at TEXT,
        created_at TEXT NOT NULL,
        skipped TEXT CHECK (skipped IN ('chat_moved_on', 'owner_stopped'))
    );

-- table runs on runs
CREATE TABLE "runs" (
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
    steered_into TEXT REFERENCES "runs"(id),
    activity_title TEXT,
    activity_outcome TEXT,
    activity_narrative TEXT,
    feed INTEGER NOT NULL DEFAULT 0 CHECK (feed IN (0, 1)),
    kind TEXT NOT NULL DEFAULT 'chat' CHECK (kind IN (
        'chat', 'scheduled', 'tidy', 'text_job',
        'memory_reflection', 'memory_review'
    ))
, instant INTEGER NOT NULL DEFAULT 0
        CHECK (instant IN (0, 1)), feed_picture_id TEXT);

-- table saved_skills on saved_skills
CREATE TABLE saved_skills (
    id TEXT PRIMARY KEY NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    revision INTEGER NOT NULL CHECK (revision >= 1),
    retired_at REAL
);

-- table scheduler_state on scheduler_state
CREATE TABLE scheduler_state (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        paused INTEGER NOT NULL CHECK (paused IN (0, 1)),
        updated_at TEXT NOT NULL
    );

-- table schedules on schedules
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
        created_at TEXT NOT NULL, consecutive_failures INTEGER NOT NULL DEFAULT 0
        CHECK (consecutive_failures >= 0), model TEXT
        CHECK (model IS NULL OR length(model) <= 100), effort TEXT
        CHECK (effort IS NULL OR effort IN ('default', 'low', 'medium', 'high')), conversation_id TEXT
        REFERENCES conversations(id) ON DELETE SET NULL, created_by TEXT NOT NULL DEFAULT 'owner'
        CHECK (created_by IN ('owner', 'agent')), source_conversation_id TEXT
        REFERENCES conversations(id) ON DELETE SET NULL,
        CHECK (
            (kind = 'cron' AND cron IS NOT NULL AND run_at IS NULL)
            OR (kind = 'once' AND cron IS NULL AND run_at IS NOT NULL)
        )
    );

-- table secret_requests on secret_requests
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

-- table skill_invocations on skill_invocations
CREATE TABLE skill_invocations (
    run_id TEXT PRIMARY KEY NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    skill_id TEXT NOT NULL REFERENCES saved_skills(id),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    request_digest TEXT NOT NULL
);

-- table skill_proposals on skill_proposals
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

-- table skill_revisions on skill_revisions
CREATE TABLE skill_revisions (
    skill_id TEXT NOT NULL REFERENCES saved_skills(id),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    title TEXT NOT NULL,
    instructions TEXT NOT NULL,
    PRIMARY KEY (skill_id, revision)
);

-- table sqlite_sequence on sqlite_sequence
CREATE TABLE sqlite_sequence(name,seq);

-- table tainted_files on tainted_files
CREATE TABLE tainted_files (
        device INTEGER NOT NULL,
        inode INTEGER NOT NULL,
        path TEXT NOT NULL,
        marked_at TEXT NOT NULL,
        PRIMARY KEY (device, inode)
    ) WITHOUT ROWID;

-- table turn_location_state on turn_location_state
CREATE TABLE turn_location_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    updated_at TEXT NOT NULL
);

-- table vault_entries on vault_entries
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

-- table vault_pending_ops on vault_pending_ops
CREATE TABLE vault_pending_ops (
    account TEXT PRIMARY KEY NOT NULL,
    op TEXT NOT NULL CHECK (op IN ('put', 'delete')),
    created_at TEXT NOT NULL
);

-- trigger skill_release_retired_body on runs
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
