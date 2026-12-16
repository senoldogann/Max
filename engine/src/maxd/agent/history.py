"""What a later run sees of earlier turns: tool digests and a history budget.

Max is stateless: every run rebuilds the conversation from stored messages
and the provider CLI keeps no session. Two pure functions keep that rebuild
faithful and bounded (task 338):

- :func:`digest_tool_uses` turns one run's tool calls and their results into
  a short record stored with the assistant message, so a fact a tool found
  in an earlier turn is still there when the owner asks about it later.
- :func:`build_history` assembles the turns a run receives. While the whole
  history fits :data:`HISTORY_BUDGET_CHARS` every turn travels verbatim,
  digest included. Past the budget the oldest turns fold into a summary the
  caller stores on the conversation (with the id of the last folded
  message as its watermark); the newest turns stay verbatim. Folding is
  extractive and deterministic: one short line per folded turn, its tool
  digest included, no provider call.

The summary is a record of earlier turns, not new instructions; the system
prompt says so, as it does for the tool record inside an assistant turn.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from maxd.attachments.records import PromptAttachment
from maxd.attachments.render import EARLIER, stub_section
from maxd.json_types import JsonValue
from maxd.providers.base import ChatMessage
from maxd.turn_location import TurnLocation

#: Characters of history one run receives, summary and digests included.
#: Roughly six thousand tokens: room for a long working chat without the
#: history crowding out the system prompt and the run's own tool results.
HISTORY_BUDGET_CHARS = 24_000
#: Reserve this many newest turns when they fit before adding a summary.
#: The current input (or, by default, the last turn) always travels whole.
KEEP_NEWEST_TURNS = 12
#: The stored summary never grows past this; its oldest lines drop first.
SUMMARY_MAX_CHARS = 6_000
_DIGEST_MAX_ENTRIES = 8
_DIGEST_RESULT_CHARS = 240
_DIGEST_ARGUMENTS_CHARS = 100
_SUMMARY_TURN_CHARS = 200
_SUMMARY_DIGEST_CHARS = 300
_SUMMARY_STUB_CHARS = 320
_SUMMARY_PREFIX = "[Summary of earlier turns in this conversation]\n"
_DIGEST_PREFIX = "\n\n[Tool record from that turn]\n"
_OMITTED_SUMMARY_LINE = "[earlier summary lines omitted]"
#: Tools whose record is a fixed line: their arguments and results hold
#: the owner's mail (addresses, subjects, bodies) or imported history
#: (queries, titles), which history keeps none of, as a private run
#: keeps no digest (review-522-r1).
_FIXED_DIGESTS: dict[str, str] = {
    "mail_search": "searched Mail",
    "mail_read": "read one mail",
    "mail_draft": "saved a draft in Mail",
    "message_draft": "saved a message draft",
    # The query and the titles it found are the owner's history (task 679).
    "history_search": "searched browser history",
}


@dataclass(frozen=True, slots=True)
class ToolUse:
    """One tool call a run made and the result it got back."""

    name: str
    arguments_json: str | None
    result: str
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class HistoryTurn:
    """One stored message as history building reads it.

    ``current`` marks a turn of the input the run answers: the owner
    message and the corrections steered into it. None of them folds.
    """

    id: str
    role: str
    text: str
    digest: str | None = None
    attachments: tuple[PromptAttachment, ...] = ()
    current: bool = False
    #: The approximate location this owner turn carried (task 460).
    location: TurnLocation | None = None


@dataclass(frozen=True, slots=True)
class HistoryWindow:
    """The turns one run receives, and the summary state to store.

    ``folded`` says this call built new summary content, so the caller
    persists ``summary`` and ``summary_through``.
    """

    messages: list[ChatMessage]
    summary: str | None
    summary_through: str | None
    folded: bool


def _collapse(text: str, limit: int) -> str:
    """``text`` on one line, cut to ``limit`` characters with an ellipsis."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "…"


#: Tools whose arguments and results are other people's words or a code.
_PRIVATE_DIGEST_TOOLS = frozenset(
    {"messages_read", "messages_send", "message_draft", "one_time_code"}
)

#: The file tools (task 322): their arguments carry file text (content,
#: old, new) and a read's result is the file itself, fenced. The record
#: keeps only the path and the text lengths, never the text, so a later
#: turn cannot replay it and no cut can drop the closing fence
#: (task 322 security review).
_FILE_DIGEST_TOOLS = frozenset(
    {"file_read", "file_list", "file_write", "file_edit", "file_trash", "file_undo", "office_file"}
)


def _file_digest(use: ToolUse) -> str:
    """One file tool's record line: name, path, text lengths, outcome."""
    path = ""
    lengths: list[str] = []
    try:
        parsed = cast(JsonValue, json.loads(use.arguments_json or ""))
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict):
        raw_path = parsed.get("path")
        if isinstance(raw_path, str):
            path = _collapse(raw_path, _DIGEST_ARGUMENTS_CHARS)
        for field in ("content", "old", "new"):
            value = parsed.get(field)
            length = parsed.get(f"{field}_length")
            if isinstance(value, str):
                lengths.append(f"{field}_length={len(value)}")
            elif isinstance(length, int):
                lengths.append(f"{field}_length={length}")
    call = f"{use.name}({path})" if path else use.name
    if lengths:
        call += " " + ", ".join(lengths)
    return f"- {call} -> {'error' if use.is_error else 'done'}"


def digest_tool_uses(uses: Sequence[ToolUse]) -> str | None:
    """A short record of a run's tool calls, or ``None`` when it made none.

    One line per call: the name, its arguments when it had any, and the
    start of its result, errors marked; a fixed-digest tool gets a fixed line
    with no argument or result. Long results and long runs of
    calls are cut, with the cut named, so the record stays a digest and
    never a second copy of the tool output.
    """
    if not uses:
        return None
    lines: list[str] = []
    for use in uses[:_DIGEST_MAX_ENTRIES]:
        if (fixed := _FIXED_DIGESTS.get(use.name)) is not None:
            lines.append(f"- {use.name} -> {'error' if use.is_error else fixed}")
            continue
        if use.name in _FILE_DIGEST_TOOLS:
            lines.append(_file_digest(use))
            continue
        if use.name in _PRIVATE_DIGEST_TOOLS:
            # Chat text, a recipient or a code never enters the stored and
            # replayed record (review 528 r1, L2): the name and the outcome only.
            lines.append(f"- {use.name} -> {'error' if use.is_error else 'done'} (withheld)")
            continue
        arguments = _collapse(use.arguments_json or "", _DIGEST_ARGUMENTS_CHARS)
        call = f"{use.name}({arguments})" if arguments and arguments != "{}" else use.name
        result = _collapse(use.result, _DIGEST_RESULT_CHARS)
        outcome = f"error: {result}" if use.is_error else result
        lines.append(f"- {call} -> {outcome}" if outcome else f"- {call}")
    if len(uses) > _DIGEST_MAX_ENTRIES:
        lines.append(f"- ... and {len(uses) - _DIGEST_MAX_ENTRIES} more tool calls")
    return "\n".join(lines)


def render_turn(turn: HistoryTurn) -> ChatMessage:
    """One turn as the provider receives it, its tool record attached.

    A location the owner opted to attach (task 460) rides as a data line
    before their own words, like the current-time line; the stored
    message keeps only the words.
    """
    text = turn.text
    if turn.location is not None and turn.role == "user":
        text = f"{turn.location.prompt_line()}\n{text}"
    if turn.digest:
        text = f"{text}{_DIGEST_PREFIX}{turn.digest}"
    return ChatMessage(turn.role, text, turn.attachments)


def _turn_size(turn: HistoryTurn) -> int:
    """The characters ``render_turn`` sends for ``turn``, bar its attachments."""
    return len(render_turn(turn).text)


def _summary_line(turn: HistoryTurn) -> str:
    """One folded turn as a summary line, its tool record kept short.

    Its attachments fold as their stubs: while the turn travelled
    verbatim each file was named by a stub (a video's on every turn,
    since its bytes reach no provider), and folding must not silently
    drop that a file — above all a video Max cannot watch — was sent.
    """
    line = f"- {turn.role}: {_collapse(turn.text, _SUMMARY_TURN_CHARS)}"
    if turn.attachments:
        stubs = " | ".join(
            _collapse(stub_section(attachment, EARLIER), _SUMMARY_STUB_CHARS)
            for attachment in turn.attachments
        )
        line += f" [attachments: {stubs}]"
    if turn.digest:
        line += f" [tools: {_collapse(turn.digest, _SUMMARY_DIGEST_CHARS)}]"
    return line


def _cap_summary(summary: str, limit: int = SUMMARY_MAX_CHARS) -> str:
    """Keep whole lines within the cap and mark omissions.

    Prioritize tool records and attachment stubs, then fill with the
    newest remaining lines. Keep their original order in the result.
    """
    if len(summary) <= limit:
        return summary
    size = len(_OMITTED_SUMMARY_LINE)
    if size > limit:
        return ""
    lines = summary.split("\n")
    kept: set[int] = set()
    passes = ((("[tools:", "[attachments:"), limit // 2), (("",), limit))
    for wanted, pass_limit in passes:
        for index in range(len(lines) - 1, -1, -1):
            line = lines[index]
            if index in kept or line == _OMITTED_SUMMARY_LINE:
                continue
            if not any(mark in line for mark in wanted):
                continue
            cost = len(line) + 1
            if size + cost > (pass_limit if kept else limit):
                continue
            kept.add(index)
            size += cost
    return "\n".join([_OMITTED_SUMMARY_LINE, *(lines[index] for index in sorted(kept))])


def _reserved_start(
    turns: Sequence[HistoryTurn], sizes: list[int], budget: int, keep_newest: int
) -> int:
    """Start of the protected suffix, which includes the whole current input."""
    if not turns:
        return 0
    start = next((index for index, turn in enumerate(turns) if turn.current), len(turns) - 1)
    size = sum(sizes[start:])
    target = max(0, len(turns) - keep_newest)
    while start > target and size + (cost := sizes[start - 1]) <= budget:
        start -= 1
        size += cost
    return start


def _present_summary(summary: str | None, budget: int) -> list[ChatMessage]:
    """Fit the displayed summary without reducing the stored summary."""
    if not summary:
        return []
    clipped = _cap_summary(summary, min(SUMMARY_MAX_CHARS, budget - len(_SUMMARY_PREFIX)))
    if not clipped or clipped == _OMITTED_SUMMARY_LINE:
        return []
    return [ChatMessage("user", f"{_SUMMARY_PREFIX}{clipped}")]


def build_history(
    turns: Sequence[HistoryTurn],
    summary: str | None,
    summary_through: str | None,
    budget: int = HISTORY_BUDGET_CHARS,
    keep_newest: int = KEEP_NEWEST_TURNS,
) -> HistoryWindow:
    """Keep recent turns verbatim before spending space on a summary.

    ``summary`` and ``summary_through`` are the conversation's stored
    summary and the id of the last message it covers; turns up to that id
    are already folded and do not travel again. The newest ``keep_newest``
    turns stay verbatim when they fit; the latest turn and every ``current``
    turn never fold, so a regenerated answer still receives the question
    whole when a steered correction is the latest turn (task 740). They
    stay whole even above budget, and then no summary adds to them.

    Reuse a known watermark only before the protected suffix. A watermark
    inside it could be from an earlier trim, or one that names no stored
    turn (the message is gone): rebuild the summary from the older turns
    instead of sending any protected turn twice or omitting it. While the
    total fits ``budget`` nothing folds; past it the oldest uncovered turns
    fold one by one until it fits. The caller stores the returned summary
    when ``folded``.
    """
    sizes = [_turn_size(turn) for turn in turns]
    reserved = _reserved_start(turns, sizes, budget, keep_newest)
    covered = -1
    if summary is not None and summary_through is not None:
        covered = next(
            (index for index, turn in enumerate(turns[:reserved]) if turn.id == summary_through),
            -1,
        )
    if covered < 0:
        summary, summary_through = None, None
    start = covered + 1
    size = sum(sizes[start:])
    while start < reserved:
        summary_size = len(_SUMMARY_PREFIX) + len(summary) if summary else 0
        if size + summary_size <= budget:
            break
        turn = turns[start]
        size -= sizes[start]
        start += 1
        line = _summary_line(turn)
        summary = _cap_summary(f"{summary}\n{line}" if summary else line)
        summary_through = turn.id
    messages = _present_summary(summary, budget - size)
    messages.extend(render_turn(turn) for turn in turns[start:])
    return HistoryWindow(messages, summary, summary_through, start > covered + 1)
