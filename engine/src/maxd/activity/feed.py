"""Derive the activity feed from finished runs and their events.

The feed is a read model over what the store already holds, not a parallel
log: one item per finished run. A run that edited SOUL.md or MEMORY.md shows
up through its ``memory_write`` / ``memory_append`` tool calls in the detail,
so memory changes need no separate item kind.

A run startup recovery interrupted is told to the owner here: recovery
writes its ``interrupted`` error event (the write stays in the store
adapter), and that event derives exactly one row titled
``RESTARTED_TITLE`` with the run's prompt as the detail. A second startup
finds the run already terminal, writes nothing, and so adds no second row.
A run the owner stopped carries a different message and keeps its prompt
as the title, so it never reads as a restart.

A scheduled run that stopped on a risky action is told here too: while the
approval is pending, the run carries one row with the schedule's name and
``WAITING_PREFIX`` plus the action summary. The row keeps the run's id, so
when the run finishes the same row becomes its normal finish row and the
feed never shows the wait and the outcome at once.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from maxd.activity.actions import ActivityActionKind, action_kinds
from maxd.memory.consolidation import PROMPT, TITLE
from maxd.recovery import INTERRUPTED_MESSAGE
from maxd.store.conversations import EngineTitleKind
from maxd.store.runs import Run, RunEvent

ActivityKind = Literal["chat", "scheduled", "interrupted", "failed"]
ActivityIcon = Literal["chat", "clock", "alert"]

#: What a row's title is: the run's prompt, or one of the engine's own
#: fallbacks when no prompt is left. The apps format the fallbacks from
#: their catalog, so a Turkish screen never shows the English text in
#: ``title``; ``title`` keeps that English text for older clients.
ActivityTitleKind = Literal["prompt", "scheduled", "chat", "restarted", "memory_tidy"]

#: What state a row is in: waiting for the owner's decision, or the run's
#: outcome once it ends. The apps use it to tell a waiting row from a
#: finished one of the same kind.
ActivityState = Literal["waiting", "finished", "failed", "interrupted"]

TITLE_LIMIT = 60
DETAIL_LIMIT = 80
WAITING_DETAIL_LIMIT = 120

#: What a scheduled run waiting for the owner says in its activity row.
WAITING_PREFIX = "Waiting for your approval: "

#: The title of the row that tells the owner a restart cut a run short.
RESTARTED_TITLE = "Max restarted before this finished"

_ICONS: dict[ActivityKind, ActivityIcon] = {
    "chat": "chat",
    "scheduled": "clock",
    "interrupted": "alert",
    "failed": "alert",
}


@dataclass(frozen=True, slots=True)
class ActivityItem:
    """One timeline row: what Max did, in one finished run.

    ``approval_id`` names the approval a waiting run asked for, so the
    apps can open it; every other row carries ``None``.

    ``state`` says what the row is, so the apps can tell a waiting row
    from a finished one of the same kind. ``approval_summary`` carries the
    raw approval summary without the English prefix in ``detail``, so the
    apps can format their own localized prefix around it; every other row
    carries ``None``. ``detail`` keeps the English sentence for older
    clients.

    ``title_kind`` says what ``title`` is: the run's prompt, or one of
    the engine's own fallbacks (``scheduled`` and ``chat`` when no prompt is
    left, ``restarted`` when a restart cut the run short, ``memory_tidy``
    for the memory tidy run). The apps format the fallbacks from their
    catalog and show a ``prompt`` title as it arrived.

    ``actions`` says what Max did, one kind per kind of tool the run used,
    in the order it used them. It is empty for a row that is not a finished
    run (waiting, failed, interrupted): those rows already say what
    happened. The apps localize the kinds; ``detail`` keeps the raw tool ids
    for older clients.

    ``conversation_title`` is the side chat's own title, for the row's
    second line and as the title when the run's message has no text;
    ``is_main_chat`` says the run belongs to the owner's main chat, so the
    apps can name that instead. Older clients ignore both.
    """

    id: str
    conversation_id: str
    kind: ActivityKind
    title: str
    title_kind: ActivityTitleKind
    detail: str
    icon: ActivityIcon
    time: str
    approval_id: str | None
    state: ActivityState
    approval_summary: str | None
    error_code: str | None
    engine_title_kind: EngineTitleKind | None
    actions: tuple[ActivityActionKind, ...]
    conversation_title: str | None
    is_main_chat: bool


def _cut(text: str, limit: int) -> str:
    """One line of whitespace-collapsed text, at most ``limit`` characters."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "…"


def _title(raw: str | None, scheduled: bool) -> tuple[ActivityTitleKind, str]:
    """The title kind and text: the prompt excerpt, the memory tidy title,
    or the scheduled/chat fallback when no prompt is left."""
    if raw == PROMPT:
        # The memory tidy run's prompt is an instruction, not a title the owner wrote.
        return "memory_tidy", TITLE
    first_line = next((line for line in (raw or "").splitlines() if line.strip()), "")
    text = _cut(first_line, TITLE_LIMIT)
    if text:
        return "prompt", text
    if scheduled:
        return "scheduled", "Scheduled work"
    return "chat", "Chat"


def prompt_excerpt(prompt: str | None) -> str:
    """The first 80 characters of a prompt, cut on a word boundary.

    Whitespace collapses first. A prompt that fits is returned whole; a
    longer one keeps whole words within the limit and ends with "…", so
    the excerpt never exceeds 80 characters. A single word longer than
    the limit has no boundary to cut on and is cut at the limit.
    """
    text = " ".join((prompt or "").split())
    if len(text) <= DETAIL_LIMIT:
        return text
    head = text[: DETAIL_LIMIT - 1]
    if text[DETAIL_LIMIT - 1] != " " and " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip() + "…"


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


def _prompt(
    run: Run, run_prompts: Mapping[str, str], schedule_prompts: Mapping[str, str]
) -> str | None:
    """The schedule's prompt for a scheduled run, else the message that
    started this run, so two runs in one chat are named by what was asked
    each time, not by the chat's first message."""
    if run.schedule_id is not None:
        prompt = schedule_prompts.get(run.schedule_id)
        if prompt is not None:
            return prompt
    return run_prompts.get(run.id)


def _waiting_approval(events: Iterable[RunEvent]) -> tuple[str, str] | None:
    """The id and summary of the approval a run asked for and has not resolved.

    The pair comes from one pass over the events, so the id and the summary
    always belong to the same request.
    """
    requested: dict[str, str] = {}
    for event in events:
        raw_id = event.data.get("approval_id")
        if event.type == "approval_requested":
            raw_summary = event.data.get("summary")
            if isinstance(raw_id, str) and isinstance(raw_summary, str):
                requested[raw_id] = raw_summary
        elif event.type == "approval_resolved" and isinstance(raw_id, str):
            requested.pop(raw_id, None)
    if not requested:
        return None
    approval_id, summary = list(requested.items())[-1]
    return approval_id, summary


def _approval_outcome(events: Iterable[RunEvent]) -> str | None:
    """The last approval resolution a run recorded, if any."""
    outcome: str | None = None
    for event in events:
        if event.type == "approval_resolved":
            status = event.data.get("status")
            outcome = status if isinstance(status, str) else None
    return outcome


def _waiting_item(
    run: Run,
    prompt: str | None,
    approval_id: str,
    summary: str,
    conversation_title: str | None,
    is_main_chat: bool,
) -> ActivityItem:
    """The row for a scheduled run that is waiting for the owner's decision."""
    title_kind, title = _title(prompt, True)
    return ActivityItem(
        id=run.id,
        conversation_id=run.conversation_id,
        kind="scheduled",
        title=title,
        title_kind=title_kind,
        detail=_cut(WAITING_PREFIX + summary, WAITING_DETAIL_LIMIT),
        icon=_ICONS["scheduled"],
        time=run.created_at,
        approval_id=approval_id,
        state="waiting",
        approval_summary=summary,
        error_code=None,
        engine_title_kind=None,
        actions=(),
        conversation_title=conversation_title,
        is_main_chat=is_main_chat,
    )


def _outcome(
    kind: ActivityKind,
    prompt: str | None,
    scheduled: bool,
    error_message: str | None,
    events: list[RunEvent],
) -> tuple[ActivityTitleKind, str, str, ActivityState, tuple[ActivityActionKind, ...]]:
    """A finished row's title, detail, state and actions, by kind."""
    if kind == "interrupted" and error_message == INTERRUPTED_MESSAGE:
        # Startup recovery cut this run short: say so, and show what the
        # owner had asked for. The row links through conversation_id,
        # the same way every other row links.
        return "restarted", RESTARTED_TITLE, prompt_excerpt(prompt), "interrupted", ()
    title_kind, title = _title(prompt, scheduled)
    if kind in ("failed", "interrupted"):
        state: ActivityState = "interrupted" if kind == "interrupted" else "failed"
        return title_kind, title, error_message or "", state, ()
    names = _tool_names(events)
    detail = ", ".join(names)
    actions = action_kinds(names)
    if title_kind == "memory_tidy":
        detail, actions = _tidy_detail(events, detail, actions)
    return title_kind, title, detail, "finished", actions


def _tidy_detail(
    events: list[RunEvent], detail: str, actions: tuple[ActivityActionKind, ...]
) -> tuple[str, tuple[ActivityActionKind, ...]]:
    """A tidy whose Memory approval was denied or expired unanswered
    ends skipped, not failed: the run is done and this line says why
    MEMORY.md was left alone."""
    outcome = _approval_outcome(events)
    if outcome == "expired":
        return "Skipped: memory approval expired without an answer", ()
    if outcome == "denied":
        return "Skipped: memory approval was denied", ()
    return detail, actions


def _item(
    run: Run,
    events: list[RunEvent],
    run_prompts: Mapping[str, str],
    schedule_prompts: Mapping[str, str],
    conversation_titles: Mapping[str, str | None],
    main_chat_id: str | None,
) -> ActivityItem | None:
    conversation_title = conversation_titles.get(run.conversation_id)
    is_main_chat = run.conversation_id == main_chat_id
    waiting = _waiting_approval(events)
    if waiting is not None and run.schedule_id is not None:
        approval_id, summary = waiting
        return _waiting_item(
            run,
            _prompt(run, run_prompts, schedule_prompts),
            approval_id,
            summary,
            conversation_title,
            is_main_chat,
        )
    error_code, error_message = _error(events)
    kind = _kind(run, error_code)
    if kind is None:
        return None
    prompt = _prompt(run, run_prompts, schedule_prompts)
    title_kind, title, detail, state, actions = _outcome(
        kind, prompt, run.schedule_id is not None, error_message, events
    )
    return ActivityItem(
        id=run.id,
        conversation_id=run.conversation_id,
        kind=kind,
        title=title,
        title_kind=title_kind,
        detail=detail,
        icon=_ICONS[kind],
        time=run.finished_at or run.created_at,
        approval_id=None,
        state=state,
        approval_summary=None,
        error_code=error_code if title_kind != "restarted" else None,
        engine_title_kind=None,
        actions=actions,
        conversation_title=conversation_title,
        is_main_chat=is_main_chat,
    )


def activity_items(
    runs: Iterable[Run],
    events: Iterable[RunEvent],
    run_prompts: Mapping[str, str],
    schedule_prompts: Mapping[str, str],
    conversation_titles: Mapping[str, str | None],
    main_chat_id: str | None,
) -> list[ActivityItem]:
    """One item per finished run, and per scheduled run waiting on an approval.

    ``run_prompts`` maps a run id to the owner's message that started it
    (the row title); ``schedule_prompts`` maps a schedule id to its prompt
    (the scheduled title, falling back to the run's message when the
    schedule is gone). ``conversation_titles`` maps a conversation id to
    its own title and ``main_chat_id`` names the owner's main chat, so a
    row can say which chat it came from. Other runs still in flight
    produce no item.
    """
    events_by_run: dict[str, list[RunEvent]] = {}
    for event in sorted(events, key=lambda event: event.id):
        events_by_run.setdefault(event.run_id, []).append(event)
    items = [
        item
        for run in runs
        if (
            item := _item(
                run,
                events_by_run.get(run.id, []),
                run_prompts,
                schedule_prompts,
                conversation_titles,
                main_chat_id,
            )
        )
        is not None
    ]
    return sorted(items, key=lambda item: (item.time, item.id), reverse=True)
