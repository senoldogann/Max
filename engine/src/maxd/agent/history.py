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
#: Newest turns that stay verbatim while folding can reach the budget
#: without touching them. A single turn larger than the whole budget is
#: the one exception: the latest turn always travels whole, because it is
#: the prompt the run must answer.
KEEP_NEWEST_TURNS = 12
#: The stored summary never grows past this; its oldest lines drop first.
SUMMARY_MAX_CHARS = 6_000
_DIGEST_MAX_ENTRIES = 8
_DIGEST_RESULT_CHARS = 240
_DIGEST_ARGUMENTS_CHARS = 100
_SUMMARY_TURN_CHARS = 200
_SUMMARY_DIGEST_CHARS = 300
_SUMMARY_STUB_CHARS = 320
_SUMMARY_HEADER = "[Summary of earlier turns in this conversation]"
_DIGEST_HEADER = "[Tool record from that turn]"
_OMITTED_SUMMARY_LINE = "[earlier summary lines omitted]"
#: Tools whose record is a fixed line: their arguments and results hold
#: the owner's mail (addresses, subjects, bodies) or imported history
#: (queries, titles), which history keeps none of, as a private run
#: keeps no digest (review-522-r1).
_FIXED_DIGESTS: dict[str, str] = {
    "mail_search": "searched Mail",
    "mail_read": "read one mail",
    "mail_draft": "saved a draft in Mail",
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

    ``folded`` says this call folded turns the stored summary did not
    cover yet, so the caller persists ``summary`` and ``summary_through``.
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
_PRIVATE_DIGEST_TOOLS = frozenset({"messages_read", "messages_send", "one_time_code"})

#: The file tools (task 322): their arguments carry file text (content,
#: old, new) and a read's result is the file itself, fenced. The record
#: keeps only the path and the text lengths, never the text, so a later
#: turn cannot replay it and no cut can drop the closing fence
#: (task 322 security review).
_FILE_DIGEST_TOOLS = frozenset(
    {"file_read", "file_list", "file_write", "file_edit", "file_trash", "file_undo"}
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
        text = f"{text}\n\n{_DIGEST_HEADER}\n{turn.digest}"
    return ChatMessage(turn.role, text, turn.attachments)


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


def _cap_summary(summary: str) -> str:
    """``summary`` within its cap, oldest lines dropped behind a marker.

    Lines carrying a tool record or an attachment stub are kept ahead of
    plain turns: a fact a tool found, and that a file was sent at all,
    are the parts of an old turn a later run most needs, and they are
    usually shorter than the prose around them.
    """
    if len(summary) <= SUMMARY_MAX_CHARS:
        return summary
    lines = summary.split("\n")
    kept: set[int] = set()
    size = len(_OMITTED_SUMMARY_LINE) + 1
    passes = ((("[tools:", "[attachments:"), SUMMARY_MAX_CHARS // 2), (("",), SUMMARY_MAX_CHARS))
    for wanted, limit in passes:
        for index in range(len(lines) - 1, -1, -1):
            line = lines[index]
            if index in kept or not any(mark in line for mark in wanted):
                continue
            if kept and size + len(line) + 1 > limit:
                continue
            kept.add(index)
            size += len(line) + 1
    return "\n".join([_OMITTED_SUMMARY_LINE, *(lines[index] for index in sorted(kept))])


def _summary_message(summary: str) -> ChatMessage:
    return ChatMessage("user", f"{_SUMMARY_HEADER}\n{summary}")


def build_history(
    turns: Sequence[HistoryTurn],
    summary: str | None,
    summary_through: str | None,
    budget: int = HISTORY_BUDGET_CHARS,
    keep_newest: int = KEEP_NEWEST_TURNS,
) -> HistoryWindow:
    """The history one run receives from the stored ``turns``.

    ``summary`` and ``summary_through`` are the conversation's stored
    summary and the id of the last message it covers; turns up to that id
    are already folded and do not travel again. A watermark that names no
    stored turn (the message is gone) refolds from scratch rather than
    trusting a summary whose coverage cannot be checked. While the total
    fits ``budget`` nothing folds. Past it, the oldest uncovered turns
    fold one by one until it fits, keeping the newest ``keep_newest``
    verbatim unless they alone pass the budget; the latest turn and every
    ``current`` turn never fold, so a regenerated answer still receives
    the question whole when a steered correction is the latest turn
    (task 740). The caller stores the returned summary when ``folded``.
    """
    covered = -1
    if summary is not None and summary_through is not None:
        covered = next(
            (index for index, turn in enumerate(turns) if turn.id == summary_through), -1
        )
    if covered < 0:
        summary, summary_through = None, None
    remaining = list(turns[covered + 1 :])
    rendered = [render_turn(turn) for turn in remaining]

    def total() -> int:
        head = len(_summary_message(summary).text) if summary else 0
        return head + sum(len(message.text) for message in rendered)

    folded = False
    while total() > budget and len(remaining) > 1 and not remaining[0].current:
        if len(remaining) <= keep_newest and total() <= budget:
            break
        turn = remaining.pop(0)
        rendered.pop(0)
        line = _summary_line(turn)
        summary = _cap_summary(f"{summary}\n{line}" if summary else line)
        summary_through = turn.id
        folded = True
    messages = [_summary_message(summary)] if summary else []
    messages.extend(rendered)
    return HistoryWindow(messages, summary, summary_through, folded)
