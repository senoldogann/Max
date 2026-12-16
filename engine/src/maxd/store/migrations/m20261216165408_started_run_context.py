"""Task 723, finding 2 of dot's audit: mark legacy runs that truly started.

Feed Generate and hook runs were stored ``running`` with
``chat_started = 0``, so a later owner follow-up in their chat dropped
both stored turns from its provider history. New runs are marked at
insert (``store/run_queue``); this backfills the ones already stored.
Only a run with evidence it started is marked: it finished ``done``,
it is still ``running``, or it left an assistant reply. A queued run
and a terminal run with no reply — a skipped slot, a waiting message
stopped before its turn — stay unmarked, so their prompt is never
executed by a later turn.
"""

SQL = """
UPDATE runs SET chat_started = 1
WHERE chat_started = 0 AND (
    status IN ('done', 'running')
    OR EXISTS (
        SELECT 1 FROM messages
        WHERE messages.run_id = runs.id AND messages.role = 'assistant'
    )
);
"""
