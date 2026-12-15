"""The run's stored title, outcome and narrative (task 539).

Written once, when the run ends, from text that already exists: the
owner's prompt names the run (a short imperative, as asked), and the
model's own reply gives the one-line outcome and the narrative
paragraph. Nothing is recomputed on read, so the activity tab shows
what was recorded even if the conversation is later edited or deleted.
No extra model call is made; a cheap summary step can replace the
reply excerpt later without changing the stored shape.
"""

import re
import sqlite3
from dataclasses import dataclass
from typing import cast

TITLE_LIMIT = 60
OUTCOME_LIMIT = 120
NARRATIVE_LIMIT = 400

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s")


@dataclass(frozen=True, slots=True)
class RunSummary:
    """What the activity row and run sheet show for one finished run."""

    title: str | None
    outcome: str | None
    narrative: str | None


def _cut(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "…"


def _first_sentence(text: str) -> str:
    flat = " ".join(text.split())
    parts = _SENTENCE_END.split(flat, maxsplit=1)
    return parts[0] if parts else flat


def build_run_summary(prompt: str | None, reply: str, error_message: str | None) -> RunSummary:
    """One run's summary from its prompt and how it ended.

    The title is the prompt's first line; the outcome is the reply's
    first sentence, or the error's first sentence for a failed run;
    the narrative is the reply's first paragraph. Empty parts stay
    ``None`` so the apps fall back to their localized wording.
    """
    first_line = next((line for line in (prompt or "").splitlines() if line.strip()), "")
    title = _cut(first_line, TITLE_LIMIT) or None
    if error_message:
        outcome = _cut(_first_sentence(error_message), OUTCOME_LIMIT) or None
        return RunSummary(title=title, outcome=outcome, narrative=outcome)
    outcome = _cut(_first_sentence(reply), OUTCOME_LIMIT) or None
    paragraph = next((part for part in reply.split("\n\n") if part.strip()), "")
    narrative = _cut(paragraph, NARRATIVE_LIMIT) or None
    return RunSummary(title=title, outcome=outcome, narrative=narrative)


def write_run_summary(
    connection: sqlite3.Connection,
    run_id: str,
    reply: str,
    error_message: str | None,
) -> None:
    """Store the summary inside the transaction that ends the run.

    The prompt is the owner message linked to the run, else the
    schedule's prompt for a scheduled run. Runs that end without
    either keep a ``None`` title and the apps word the fallback.
    """
    row = cast(
        "tuple[str | None] | None",
        connection.execute(
            "SELECT COALESCE("
            " (SELECT m.text FROM messages m WHERE m.run_id = runs.id"
            "  AND m.role = 'user' ORDER BY m.rowid LIMIT 1),"
            " (SELECT s.prompt FROM schedules s WHERE s.id = runs.schedule_id))"
            " FROM runs WHERE runs.id = ?",
            (run_id,),
        ).fetchone(),
    )
    summary = build_run_summary(row[0] if row else None, reply, error_message)
    connection.execute(
        "UPDATE runs SET activity_title = ?, activity_outcome = ?,"
        " activity_narrative = ? WHERE id = ?",
        (summary.title, summary.outcome, summary.narrative, run_id),
    )
