"""Conversation taint (task 319).

Untrusted text (a web page, a web search, a video's captions, another app's
window) has entered the conversation; it never clears. Existing conversations
that already used one of those tools start tainted, because their history
replays into every later turn: the backfill reads the stored tool calls with
the names ``maxd.agent.taint.taints_conversation`` knows today, plus
``memory_recall``: a historical recall carries no hit provenance, so its
caller starts tainted conservatively even though new recalls mark only on a
tainted hit. A row whose data is not JSON is skipped, never fails the
migration.
"""

SQL = """
    ALTER TABLE conversations ADD COLUMN tainted INTEGER NOT NULL DEFAULT 0
        CHECK (tainted IN (0, 1));
    UPDATE conversations SET tainted = 1 WHERE id IN (
        SELECT r.conversation_id FROM runs r JOIN run_events e ON e.run_id = r.id
        WHERE e.type = 'tool_call' AND (
            CASE WHEN json_valid(e.data) THEN json_extract(e.data, '$.name') END
                IN ('web_search', 'flight_search', 'web_fetch', 'watch_video', 'desktop_look',
                    'desktop_act', 'desktop_search', 'desktop_apps',
                    'safari_open', 'safari_read', 'safari_act',
                    'calendar_events',
                    'reminders_list', 'messages_read', 'one_time_code',
                    'mail_search', 'mail_read',
                    'memory_recall', 'shell_run', 'shell_poll', 'shell_kill')
            OR substr(
                CASE WHEN json_valid(e.data) THEN json_extract(e.data, '$.name') END, 1, 8
            ) = 'browser_'
        )
    );
    """
