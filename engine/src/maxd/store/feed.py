"""Feed projection over schedules, their runs and the actual run events."""

from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast

from maxd.feed import feed_summary
from maxd.store.conversation_text import short_line
from maxd.store.db import connect

type FeedStatus = Literal["done", "failed", "interrupted"]

_QUERY = """
WITH recent AS (
    SELECT r.id, r.schedule_id, r.conversation_id, r.finished_at, r.status,
           coalesce(
               (SELECT m.text FROM messages m WHERE m.conversation_id = r.conversation_id
                    AND m.created_at = r.created_at AND m.role = 'user' ORDER BY m.id LIMIT 1),
               s.prompt, 'Scheduled work'
           ) AS title
    FROM runs r
    LEFT JOIN schedules s ON s.id = r.schedule_id
    WHERE r.schedule_id IS NOT NULL AND r.finished_at IS NOT NULL
        AND r.status IN ('done', 'error')
    ORDER BY r.finished_at DESC, r.id DESC
    LIMIT ?
)
SELECT r.id, r.schedule_id, r.conversation_id, r.finished_at, r.status, r.title,
       e.type, json_extract(e.data, '$.text'), json_extract(e.data, '$.code'),
       json_extract(e.data, '$.message'), json_extract(e.data, '$.starts_turn')
FROM recent r
LEFT JOIN run_events e ON e.run_id = r.id AND (
    (r.status = 'done' AND e.type = 'text_delta') OR (r.status = 'error' AND e.type = 'error')
)
ORDER BY r.finished_at DESC, r.id DESC, e.id
"""

type _Row = tuple[
    str, str, str, str, str, str, str | None, str | None, str | None, str | None, int | None
]


@dataclass(frozen=True, slots=True)
class FeedItem:
    id: str
    schedule_id: str
    conversation_id: str
    finished_at: str
    status: FeedStatus
    title: str
    summary: str


@dataclass(slots=True)
class _Result:
    id: str
    schedule_id: str
    conversation_id: str
    finished_at: str
    status: FeedStatus
    title: str
    chunks: list[str] = field(default_factory=list)
    failure: str = ""

    def finish(self) -> FeedItem:
        text = "".join(self.chunks) if self.status == "done" else self.failure
        return FeedItem(
            self.id,
            self.schedule_id,
            self.conversation_id,
            self.finished_at,
            self.status,
            short_line(self.title, 120),
            feed_summary(text),
        )


def list_feed(database_path: Path, limit: int) -> list[FeedItem]:
    """Read the latest finished scheduled runs, with no per-run DB calls."""
    results: dict[str, _Result] = {}
    with closing(connect(database_path)) as db:
        for raw in db.execute(_QUERY, (limit,)):
            run, schedule, chat, finished, status, title, kind, delta, code, error, starts_turn = (
                cast(_Row, raw)
            )
            result = results.get(run)
            if result is None:
                result = _Result(
                    run, schedule, chat, finished, "done" if status == "done" else "failed", title
                )
                results[run] = result
            if kind == "text_delta" and delta is not None:
                if starts_turn == 1:
                    result.chunks.clear()
                result.chunks.append(delta)
            elif kind == "error":
                result.status = "interrupted" if code == "interrupted" else "failed"
                result.failure = error or ""
    return [result.finish() for result in results.values()]
