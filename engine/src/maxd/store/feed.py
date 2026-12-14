"""Feed projection over schedules, their runs and the actual run events.

A row's title is the run's own stored user message, matched by
``messages.run_id``: in a home chat (task 566) owner messages sit
around the scheduled turn, so a created-at match would be ambiguous.
A legacy run stored before the link existed (version 22 and earlier,
in its own scheduled conversation) matches its unlinked prompt by
conversation and exact timestamp instead, so editing or deleting the
schedule cannot rename a finished run. Only a run with neither keeps
the schedule's live prompt as its title.
"""

from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast

from maxd.feed import feed_summary
from maxd.run_error_detail import RunErrorDetail, error_detail
from maxd.store.conversation_text import short_line
from maxd.store.db import connect

type FeedStatus = Literal["done", "failed", "interrupted"]

#: What a feed row's title is: the run's prompt, or the engine's own
#: fallback when no prompt is left. The apps format the fallback from
#: their catalog, so a Turkish screen never shows the English text in
#: ``title``; ``title`` keeps that English text for older clients.
type FeedTitleKind = Literal["prompt", "scheduled"]

_QUERY = """
WITH recent AS (
    SELECT r.id, r.schedule_id, r.conversation_id, r.finished_at, r.status,
           COALESCE(
               (SELECT m.text FROM messages m WHERE m.run_id = r.id AND m.role = 'user'
                    ORDER BY m.rowid LIMIT 1),
               CASE WHEN c.kind = 'schedule' THEN
                   (SELECT m.text FROM messages m
                        WHERE m.conversation_id = r.conversation_id AND m.role = 'user'
                            AND m.run_id IS NULL AND m.kind IS NULL
                            AND m.created_at = r.created_at
                        ORDER BY m.rowid LIMIT 1)
               END)
               AS first_text,
           s.prompt AS schedule_prompt
    FROM runs r
    LEFT JOIN schedules s ON s.id = r.schedule_id
    LEFT JOIN conversations c ON c.id = r.conversation_id
    WHERE r.schedule_id IS NOT NULL AND r.finished_at IS NOT NULL
        AND r.status IN ('done', 'error')
    ORDER BY r.finished_at DESC, r.id DESC
    LIMIT ?
)
SELECT r.id, r.schedule_id, r.conversation_id, r.finished_at, r.status,
       r.first_text, r.schedule_prompt,
       e.type, json_extract(e.data, '$.text'), json_extract(e.data, '$.code'),
       json_extract(e.data, '$.message'), json_extract(e.data, '$.starts_turn'),
       json_extract(e.data, '$.resets_at')
FROM recent r
LEFT JOIN run_events e ON e.run_id = r.id AND (
    (r.status = 'done' AND e.type = 'text_delta') OR (r.status = 'error' AND e.type = 'error')
)
ORDER BY r.finished_at DESC, r.id DESC, e.id
"""

type _Row = tuple[
    str,
    str,
    str,
    str,
    str,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    int | None,
    int | None,
]


@dataclass(frozen=True, slots=True)
class FeedItem:
    id: str
    schedule_id: str
    conversation_id: str
    finished_at: str
    status: FeedStatus
    title: str
    title_kind: FeedTitleKind
    summary: str
    error_code: str | None
    error_detail: RunErrorDetail | None


@dataclass(slots=True)
class _Result:
    id: str
    schedule_id: str
    conversation_id: str
    finished_at: str
    status: FeedStatus
    first_text: str | None
    schedule_prompt: str | None
    chunks: list[str] = field(default_factory=list)
    failure: str = ""
    error_code: str | None = None
    resets_at: int | None = None

    def finish(self) -> FeedItem:
        text = "".join(self.chunks) if self.status == "done" else self.failure
        prompt = self.first_text or self.schedule_prompt
        if prompt:
            title_kind: FeedTitleKind = "prompt"
            title = short_line(prompt, 120)
        else:
            title_kind = "scheduled"
            title = "Scheduled work"
        return FeedItem(
            self.id,
            self.schedule_id,
            self.conversation_id,
            self.finished_at,
            self.status,
            title,
            title_kind,
            feed_summary(text),
            self.error_code,
            error_detail(self.error_code, self.failure, self.resets_at)
            if self.error_code
            else None,
        )


def list_feed(database_path: Path, limit: int) -> list[FeedItem]:
    """Read the latest finished scheduled runs, with no per-run DB calls."""
    results: dict[str, _Result] = {}
    with closing(connect(database_path)) as db:
        for raw in db.execute(_QUERY, (limit,)):
            (
                run,
                schedule,
                chat,
                finished,
                status,
                first_text,
                schedule_prompt,
                kind,
                delta,
                code,
                error,
                starts_turn,
                resets_at,
            ) = cast(_Row, raw)
            result = results.get(run)
            if result is None:
                result = _Result(
                    run,
                    schedule,
                    chat,
                    finished,
                    "done" if status == "done" else "failed",
                    first_text,
                    schedule_prompt,
                )
                results[run] = result
            if kind == "text_delta" and delta is not None:
                if starts_turn == 1:
                    result.chunks.clear()
                result.chunks.append(delta)
            elif kind == "error":
                result.status = "interrupted" if code == "interrupted" else "failed"
                result.failure = error or ""
                result.error_code = code
                result.resets_at = resets_at
    return [result.finish() for result in results.values()]
