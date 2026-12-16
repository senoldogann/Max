"""What one memory reflection pass may read: pure input selection (task 544).

Owner messages after the conversation's watermark, at most 40 messages or
24 KiB of kept text, pasted-looking paragraphs dropped, never assistant
replies and never a scheduled run's prompt turn (``role='user'`` with
``kind='scheduled_event'`` is not the owner). The watermark is the
``(created_at, id)`` pair (the stored contract from slice 1): every
comparison and the sort use the pair, so a deferred message sharing the
watermark's timestamp is read by the next pass, never skipped. The
selection's ``examined_through`` / ``examined_through_id`` pair is the
watermark the caller stores after the pass.

No pasted-paragraph heuristic existed in the memory or tidy code, so
:func:`is_pasted_paragraph` proposes one: structural paste shapes (fences,
forwarded mail, blockquotes, tables/logs/code) at any length, bulk over
2000 characters, and long text carrying a URL or email. Short owner
paragraphs are never dropped on length alone. The slice 3 corpus gate is
where the thresholds get tuned; the unit tests pin them meanwhile.
"""

import re
from dataclasses import dataclass
from datetime import datetime

from maxd.memory.entries import OwnerMessage, parse, prompt_copy
from maxd.memory.entry_content import fold
from maxd.memory.files import MEMORY_BUDGET_BYTES

MAX_MESSAGES = 40
MAX_BYTES = 24 * 1024
_BULK_CHARS = 2000
_LONG_CHARS = 1000

_FENCE = re.compile(r" {0,3}(```|~~~)")
# Matched against fold()ed text, so Turkish dotted/dotless I in
# "İletilen ileti" / "GÖNDERİLDİ:" folds the way the pattern expects.
_FORWARDED = re.compile(r"forwarded message|iletilen mesaj|iletilen ileti")
_HEADER = re.compile(r"^(?:from|sent|subject|to|cc|kimden|konu|gönderildi|kime):")
_LOG_LINE = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}")
_LINK = re.compile(r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.IGNORECASE)
_COPY_KEY = re.compile(r"- .* _([a-z0-9]+(?:-[a-z0-9]+){0,5})_$")


@dataclass(frozen=True, slots=True)
class MessageIn:
    """One stored message row, as the reflection adapter reads it."""

    id: str
    role: str
    kind: str | None  # "scheduled_event" on a scheduled run's prompt turn
    text: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SelectedMessage:
    """One owner message as the pass reads it, pasted paragraphs dropped."""

    text: str
    created_at: datetime
    dropped_paragraphs: int = 0
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class Selection:
    """The pass's input and where the watermark may move to.

    The ``(examined_through, examined_through_id)`` pair covers every
    examined owner message, including ones dropped whole as paste, so
    the watermark can pass them instead of re-selecting them forever;
    both are None when nothing was examined. ``deferred`` owner
    messages were left after the pair by the caps.
    """

    messages: tuple[SelectedMessage, ...]
    examined_through: datetime | None
    examined_through_id: str | None
    deferred: int
    dropped_paragraphs: int

    @property
    def truncated(self) -> bool:
        """Whether any selected message was cut to the byte cap (logging)."""
        return any(message.truncated for message in self.messages)

    @property
    def owner_messages(self) -> tuple[OwnerMessage, ...]:
        """The selection in the shape quote checking already consumes."""
        return tuple((message.text, message.created_at) for message in self.messages)


def _paragraphs(text: str) -> list[str]:
    """Blank-line-separated paragraphs; a fenced block is its own unit.

    A fence boundary splits even without a blank line, so an intro line
    typed above a paste ("look at this:\n```...") stays its own
    paragraph and the fenced block is dropped whole instead of the
    combined paragraph slipping past the fence check.
    """
    paragraphs: list[str] = []
    current: list[str] = []
    fence: str | None = None

    def flush() -> None:
        if current:
            paragraphs.append("\n".join(current))
            current.clear()

    for line in text.split("\n"):
        marker = _FENCE.match(line)
        if marker:
            token = marker.group(1)
            if fence is None:
                flush()
                fence = token
                current.append(line)
            elif token[0] == fence[0]:
                current.append(line)
                fence = None
                flush()
            else:
                current.append(line)
            continue
        if fence is None and not line.strip():
            flush()
            continue
        current.append(line)
    flush()
    return paragraphs


def _mostly(lines: list[str], shaped: int) -> bool:
    return shaped * 5 >= len(lines) * 3  # at least 60%


def is_pasted_paragraph(paragraph: str) -> bool:
    """Whether one paragraph looks pasted rather than typed by the owner."""
    text = paragraph.strip()
    if not text:
        return False
    lines = [line for line in text.split("\n") if line.strip()]
    # Any fence line anywhere: a paragraph that still mixes an intro
    # with a fenced block (direct callers, odd shapes) is paste.
    if any(_FENCE.match(line) for line in lines):
        return True
    if _FORWARDED.search(fold(text)):
        return True
    if sum(1 for line in lines if _HEADER.match(fold(line.strip()))) >= 2:
        return True
    if len(lines) >= 2 and _mostly(
        lines, sum(1 for line in lines if line.lstrip().startswith(">"))
    ):
        return True
    if len(lines) >= 4:
        shaped = sum(
            1
            for line in lines
            if line.count("|") >= 2 or _LOG_LINE.match(line.strip()) or line.strip()[:1] in "{[<"
        )
        if _mostly(lines, shaped):
            return True
    if len(lines) >= 3:
        code = sum(
            1
            for line in lines
            if line.startswith(("    ", "\t")) or line.rstrip().endswith((";", "{", "}"))
        )
        if code * 2 >= len(lines):
            return True
    if len(text) > _BULK_CHARS:
        return True
    return len(text) > _LONG_CHARS and _LINK.search(text) is not None


def drop_pasted(text: str) -> tuple[str, int]:
    """``text`` without its pasted-looking paragraphs, and how many went."""
    kept: list[str] = []
    dropped = 0
    for paragraph in _paragraphs(text):
        if is_pasted_paragraph(paragraph):
            dropped += 1
        elif paragraph.strip():
            kept.append(paragraph.strip())
    return "\n\n".join(kept), dropped


def _truncate(text: str, max_bytes: int) -> str:
    """``text`` cut to ``max_bytes`` UTF-8 bytes on a char boundary."""
    cut = text.encode("utf-8")[:max_bytes]
    return cut.decode("utf-8", errors="ignore").rstrip()


def select_input(
    messages: tuple[MessageIn, ...],
    watermark: datetime,
    watermark_id: str = "",
    *,
    max_messages: int = MAX_MESSAGES,
    max_bytes: int = MAX_BYTES,
) -> Selection:
    """The owner messages one reflection pass may read, oldest first.

    Stops at the first message that would exceed the byte cap, so order
    is preserved and nothing is skipped ahead of; the one exception is a
    first message that alone exceeds the cap, truncated instead of
    deferred so it cannot wedge the conversation behind it.

    The watermark is the ``(created_at, id)`` pair; ``watermark_id``
    defaults to ``""`` (the stored NULL id, coalesced), which selects
    every message at the watermark timestamp. Advance is a prefix of
    the pair order: the examined pair is the last examined message, so
    a same-timestamp message deferred by the caps stays after it and
    the next pass selects it.
    """
    floor = (watermark, watermark_id)
    owner = sorted(
        (
            message
            for message in messages
            if message.role == "user"
            and message.kind is None
            and (message.created_at, message.id) > floor
        ),
        key=lambda message: (message.created_at, message.id),
    )
    selected: list[SelectedMessage] = []
    examined_through: datetime | None = None
    examined_through_id: str | None = None
    dropped_total = 0
    used = 0
    examined = 0
    for message in owner:
        if examined >= max_messages:
            break
        kept, dropped = drop_pasted(message.text)
        size = len(kept.encode("utf-8"))
        if kept and used + size > max_bytes:
            if examined == 0:
                kept = _truncate(kept, max_bytes)
                selected.append(SelectedMessage(kept, message.created_at, dropped, truncated=True))
                examined += 1
                dropped_total += dropped
                examined_through = message.created_at
                examined_through_id = message.id
            break
        examined += 1
        dropped_total += dropped
        examined_through = message.created_at
        examined_through_id = message.id
        if kept:
            used += size
            selected.append(SelectedMessage(kept, message.created_at, dropped))
    return Selection(
        messages=tuple(selected),
        examined_through=examined_through,
        examined_through_id=examined_through_id,
        deferred=len(owner) - examined,
        dropped_paragraphs=dropped_total,
    )


def _cut_bytes(text: str, limit: int) -> str:
    kept = text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")
    head, separator, _ = kept.rpartition("\n")
    return head if separator else kept


def _tail_bytes(text: str, limit: int) -> str:
    kept = text.encode("utf-8")[-limit:].decode("utf-8", errors="ignore")
    _, separator, tail = kept.partition("\n")
    return tail if separator else kept


def _cap_copy(copy: str) -> tuple[str, bool]:
    """``copy`` capped at the 16 KiB prompt budget, head 75% / tail 25%.

    Same shape as ``agent.prompt.cap_memory_text`` (which this layer
    cannot import without a cycle): under budget the stripped copy is
    returned as is, over it the omitted middle is named by a marker
    and the whole copy fits the budget.
    """
    stripped = copy.strip()
    data = stripped.encode("utf-8")
    if len(data) <= MEMORY_BUDGET_BYTES:
        return stripped, False
    marker = "[... {omitted} bytes of MEMORY.md omitted: over the 16 KiB prompt budget ...]"
    room = MEMORY_BUDGET_BYTES - len(marker.format(omitted=len(data)).encode("utf-8")) - 2
    head = _cut_bytes(stripped, room * 3 // 4)
    tail = _tail_bytes(stripped, room - room * 3 // 4)
    omitted = len(data) - len(head.encode("utf-8")) - len(tail.encode("utf-8"))
    return f"{head}\n{marker.format(omitted=omitted)}\n{tail}", True


def prompt_entries(
    file_text: str, chat_saved_keys: frozenset[str]
) -> tuple[str, tuple[str, ...], frozenset[str] | None]:
    """Current entries as the model sees them, plus keys chat already saved.

    The copy is capped at the same 16 KiB budget as the chat prompt
    copy, and ``copy_keys`` is derived from that capped copy (None
    when nothing was cut, matching ``visible_keys``), so the checker
    and the writer restrict updates to exactly the keys the model was
    handed. ``chat_saved_keys`` comes from the store (committed
    ``actor='chat'`` rows name keys by hash, so the adapter
    intersects); only saved keys visible in the copy are named, so
    reflection knows what not to re-add.
    """
    copy, cut = _cap_copy(prompt_copy(file_text))
    # Keys are read off the capped copy's own "_key_" tails, intersected
    # with the file's real keys: parse() of a prompt copy derives fresh
    # l- keys from the shrunk tails, which would name no real key.
    present = {entry.key for entry in parse(file_text).entries}
    named = {
        match.group(1) for line in copy.splitlines() if (match := _COPY_KEY.match(line)) is not None
    }
    visible = present & named
    return copy, tuple(sorted(chat_saved_keys & visible)), frozenset(visible) if cut else None
