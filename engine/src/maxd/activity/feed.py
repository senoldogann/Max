"""Derive the activity feed from finished runs and their events.

The feed is a read model over what the store already holds, not a parallel
log: one item per finished run. A run that edited SOUL.md or MEMORY.md shows
up through its ``memory_write`` / ``memory_append`` tool calls in the detail,
so memory changes need no separate item kind.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from maxd.store.runs import Run, RunEvent

ActivityKind = Literal["chat", "scheduled", "interrupted", "failed"]
ActivityIcon = Literal["chat", "clock", "alert"]

TITLE_LIMIT = 60

_ICONS: dict[ActivityKind, ActivityIcon] = {
    "chat": "chat",
    "scheduled": "clock",
    "interrupted": "alert",
    "failed": "alert",
}


@dataclass(frozen=True, slots=True)
class ActivityItem:
    """One timeline row: what Max did, in one finished run."""

    id: str
    conversation_id: str
    kind: ActivityKind
    title: str
    detail: str
    icon: ActivityIcon
    time: str


def _title(raw: str | None, fallback: str) -> str:
    text = " ".join((raw or "").split())
    if not text:
        return fallback
    if len(text) <= TITLE_LIMIT:
        return text
    return text[: TITLE_LIMIT - 1].rstrip() + "…"


def _tool_names(events: Iterable[RunEvent]) -> list[str]:
    names: list[str] = []
    for event in events:
        if event.type != "tool_call":
            continue
        name = event.data.get("name")
        if isinstance(name, str) and name and name not in names:
            names.append(name)
    return names


def _error(events: Iterable[RunEvent]) -> tuple[str | None, str | None]:
    """The run's terminal error code and message, if it recorded one."""
    code: str | None = None
    message: str | None = None
    for event in events:
        if event.type != "error":
            continue
        raw_code = event.data.get("code")
        raw_message = event.data.get("message")
        code = raw_code if isinstance(raw_code, str) else None
        message = raw_message if isinstance(raw_message, str) else None
    return code, message


def _kind(run: Run, error_code: str | None) -> ActivityKind | None:
    if run.status not in ("done", "error"):
        return None
    if error_code == "interrupted":
        return "interrupted"
    if run.status == "error":
        return "failed"
    if run.schedule_id is not None:
        return "scheduled"
    return "chat"


def _item(
    run: Run,
    events: list[RunEvent],
    first_user_messages: Mapping[str, str],
    schedule_prompts: Mapping[str, str],
) -> ActivityItem | None:
    error_code, error_message = _error(events)
    kind = _kind(run, error_code)
    if kind is None:
        return None
    if run.schedule_id is not None:
        raw_title = schedule_prompts.get(run.schedule_id)
        if raw_title is None:
            raw_title = first_user_messages.get(run.conversation_id)
        fallback = "Scheduled work"
    else:
        raw_title = first_user_messages.get(run.conversation_id)
        fallback = "Chat"
    if kind in ("failed", "interrupted"):
        detail = error_message or ""
    else:
        detail = ", ".join(_tool_names(events))
    return ActivityItem(
        id=run.id,
        conversation_id=run.conversation_id,
        kind=kind,
        title=_title(raw_title, fallback),
        detail=detail,
        icon=_ICONS[kind],
        time=run.finished_at or run.created_at,
    )


def activity_items(
    runs: Iterable[Run],
    events: Iterable[RunEvent],
    first_user_messages: Mapping[str, str],
    schedule_prompts: Mapping[str, str],
) -> list[ActivityItem]:
    """One item per finished run, newest first.

    ``first_user_messages`` maps a conversation id to its first user message
    (the chat title); ``schedule_prompts`` maps a schedule id to its prompt
    (the scheduled title, falling back to the run's first user message when
    the schedule is gone). Runs still in flight produce no item.
    """
    events_by_run: dict[str, list[RunEvent]] = {}
    for event in sorted(events, key=lambda event: event.id):
        events_by_run.setdefault(event.run_id, []).append(event)
    items = [
        item
        for run in runs
        if (
            item := _item(run, events_by_run.get(run.id, []), first_user_messages, schedule_prompts)
        )
        is not None
    ]
    return sorted(items, key=lambda item: (item.time, item.id), reverse=True)
