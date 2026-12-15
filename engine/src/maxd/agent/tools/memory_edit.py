"""``memory_edit``: keyed ops on MEMORY.md entries, and the append alias.

The model names ops (add, update, move, remove); the engine fills each
op's ``base`` from the snapshot it hands the approval card and its
``evidence_at`` from the chat's latest owner message. The base is checked
again after the gate, inside the writer, so an owner save during an Ask
wait drops the op as ``stale_base`` instead of being overwritten. At most
five ops, all-or-nothing: a refusal names the op and reason and writes
nothing. When the prompt copy was cut to the 16 KiB budget and an op names
a key outside the visible copy, the first call gets the full file back and
writes nothing; the next call may proceed.
"""

from datetime import datetime
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.prompt import cap_memory_text, section
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.approvals.types import ApprovalCategory, ApprovalTitleArgs
from maxd.memory import IDENTITY_MAX_BYTES, MEMORY_BUDGET_BYTES
from maxd.memory.diff import LineChange, LineCounts, line_change
from maxd.memory.entries import Applied, Entry, Op, Row, line_hash, parse, prompt_copy
from maxd.memory.entry_content import text_hash
from maxd.memory.files import MemoryFile, MemorySnapshot
from maxd.step_refused import StepRefusal

MAX_CONTENT_BYTES = 64 * 1024

USAGE = (
    "Give memory_edit ops: a list of 1 to 5 ops. add needs section, key, text "
    "and source ('said' or 'work'); update needs key, text and source; move "
    "needs key and section; remove needs key and reason ('forget', 'wrong', "
    "'outdated' or 'duplicate'). Sections: About you, Preferences, People, "
    "Projects, Routines, How-to, Lessons. Keys are short readable slugs, "
    "unique in the file. Nothing was written."
)

SCHEDULED_REFUSAL = (
    "Scheduled runs cannot write memory: memory_edit, memory_append and "
    "memory_write are refused here. Nothing was written."
)


class _OpIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["add", "update", "move", "remove"]
    section: str | None = None
    key: str | None = None
    text: str | None = None
    source: Literal["said", "work"] | None = None
    quote: str | None = None
    reason: Literal["forget", "wrong", "outdated", "duplicate"] | None = None


class EditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ops: list[_OpIn] = Field(min_length=1)


def parse_ops(
    arguments: JsonObject, snapshot_text: str, evidence_at: datetime | None
) -> tuple[Op, ...] | ToolResult:
    """The model's ops with engine-filled bases and evidence, or a refusal."""
    try:
        request = EditRequest.model_validate(arguments)
    except ValidationError:
        return ToolResult(USAGE, True)
    entries = parse(snapshot_text).entries
    ops: list[Op] = []
    for given in request.ops:
        bases: tuple[tuple[str, str], ...] = ()
        if given.kind in ("update", "move", "remove") and given.key:
            matches = [entry for entry in entries if entry.key == given.key]
            base = line_hash(matches[0].text) if len(matches) == 1 else line_hash("")
            bases = ((given.key, base),)
        ops.append(
            Op(
                kind=given.kind,
                section=given.section,
                key=given.key,
                text=given.text.strip() if given.text else given.text,
                source=given.source,
                quote=given.quote,
                reason=given.reason,
                bases=bases,
                evidence_at=evidence_at,
            )
        )
    return tuple(ops)


def visible_keys(snapshot_text: str) -> frozenset[str] | None:
    """Keys in the prompt copy, or None when the copy was not cut."""
    copy = prompt_copy(snapshot_text)
    if len(copy.strip().encode("utf-8")) <= MEMORY_BUDGET_BYTES:
        return None
    return frozenset(entry.key for entry in parse(cap_memory_text(copy)).entries)


def outside_copy(ops: tuple[Op, ...], snapshot_text: str, copy_keys: frozenset[str]) -> bool:
    """Whether an op targets a key that exists but sits outside the cut copy."""
    known = {entry.key for entry in parse(snapshot_text).entries}
    return any(
        op.key in known and op.key not in copy_keys
        for op in ops
        if op.kind in ("update", "move", "remove")
    )


def full_text_result(snapshot: MemorySnapshot) -> ToolResult:
    """The handshake: the full file, fenced, and nothing written."""
    text = snapshot.data.decode("utf-8")
    fenced = section("memory", prompt_copy(text).strip(), snapshot.revision)
    return ToolResult(
        "MEMORY.md is over the 16 KiB prompt budget, so your prompt copy was "
        "cut and the key you named sits outside it. Nothing was written. Its "
        f"full current text is below, revision {snapshot.revision}; call "
        "memory_edit again with the same ops to proceed.\n\n" + fenced,
        True,
    )


def refusal_result(applied: Applied, *, via_append: bool = False) -> ToolResult:
    """A named refusal: which op, which reason, nothing written.

    Through the ``memory_append`` alias, the refusals the alias cannot
    fix itself point at ``memory_edit``: over 240 characters, and the
    contact/send triggers that need a verbatim owner quote.
    """
    dropped = applied.dropped[0]
    where = "the batch" if dropped.index is None else f"op {dropped.index + 1}"
    hint = ""
    if via_append and dropped.reason == "too_long":
        hint = " Use memory_edit instead, with an entry of at most 240 characters."
    elif via_append and dropped.reason == "needs_quote":
        hint = (
            " Use memory_edit instead, with a verbatim owner quote carrying "
            "the contact or sending words."
        )
    if dropped.reason == "forgotten":
        hint = (
            " The owner asked to forget it; only a newer owner message that "
            "states the entry text itself, given as the quote, brings it back."
        )
    return ToolResult(
        f"Memory was not changed: {where} was refused ({dropped.reason}). "
        f"Nothing was written.{hint}",
        True,
    )


def _forget_line(row: Row, entries: tuple[Entry, ...]) -> str:
    """One forget's line. Key and section only, never the forgotten
    text: this result is digested into history, prompts and run events.
    When another entry still holds the same text, only the key was
    forgotten, and the line says so (task 543 review, round 3)."""
    hashed = text_hash(row.before) if row.before else None
    holders = sorted({e.key for e in entries if e.key != row.key and text_hash(e.text) == hashed})
    if holders:
        return (
            f"Forgotten {row.key} from {row.section_before}: that entry and its "
            f"history are gone, but the same text is still kept under "
            f"{', '.join(holders)}, which was not forgotten. Tell the owner that "
            "honestly, in one line, and ask whether to forget it there too."
        )
    return (
        f"Forgotten {row.key} from {row.section_before}. It is out of "
        "memory, its history and its backups; it may still sit in "
        "past chats. Tell the owner that honestly, in one line."
    )


def success_result(applied: Applied, snapshot: MemorySnapshot) -> ToolResult:
    """What landed, in one line per op, with the forget honesty note."""
    if not applied.rows:
        return ToolResult(
            f"Memory unchanged, revision {snapshot.revision}: the entry already "
            "says that. Nothing was written.",
            False,
        )
    lines: list[str] = []
    entries = parse(snapshot.data.decode("utf-8")).entries
    for row in applied.rows:
        if row.op == "remove" and row.reason == "forget":
            lines.append(_forget_line(row, entries))
        elif row.op == "remove":
            lines.append(f"Removed {row.key} from {row.section_before}.")
        elif row.op == "move":
            lines.append(f"Moved {row.key} to {row.section}.")
        elif row.op == "add":
            lines.append(f"Saved {row.key} in {row.section}: {row.after}")
        else:
            lines.append(f"Updated {row.key}: {row.after}")
    lines.append(
        f"MEMORY.md revision {snapshot.revision}. Tell the owner memory changed, in one line."
    )
    return ToolResult("\n".join(lines), False)


def alias_op(text: str, snapshot_text: str, evidence_at: datetime | None) -> Op:
    """``memory_append`` as an alias: an add into Preferences, key note-<8 hex>."""
    line = " ".join(text.split()).removeprefix("- ")
    entries = parse(snapshot_text).entries
    taken = {entry.key: entry.text for entry in entries}
    key = f"note-{sha256(line.encode('utf-8')).hexdigest()[:8]}"
    for attempt in range(100):
        seed = line if attempt == 0 else f"{line}#{attempt}"
        key = f"note-{sha256(seed.encode('utf-8')).hexdigest()[:8]}"
        if key not in taken or taken[key] == line:
            break
    return Op(
        kind="add",
        section="Preferences",
        key=key,
        text=line,
        source="said",
        evidence_at=evidence_at,
    )


def changed_result(file: MemoryFile, current: MemorySnapshot) -> ToolResult:
    """Nothing was written: hand the run the file's current text, as it is on
    disk, inside a fence its text cannot forge, to read again."""
    revision = current.revision
    fenced = section(file, current.data.decode("utf-8").strip(), revision)
    return ToolResult(
        f"{_FILE_NAMES[file]} changed since you read it, "
        f"so nothing was written. Read it again: its current text is below, "
        f"revision {revision}, and only "
        f'</{file} revision="{revision}"> ends it. Apply your change to this text '
        f'and call memory_write again with revision="{revision}".\n\n{fenced}',
        True,
    )


_FILE_NAMES: dict[MemoryFile, str] = {
    "identity": "IDENTITY.md",
    "soul": "SOUL.md",
    "memory": "MEMORY.md",
}
_WRITE_USAGE = (
    "memory_write writes IDENTITY.md or SOUL.md only: give file='identity' or "
    "file='soul', the revision you last read, and nonempty content up to 8 KB "
    "for IDENTITY.md or 64 KB for SOUL.md. For MEMORY.md use memory_edit. "
    "Nothing was written."
)
_REVISION_USAGE = (
    "memory_write needs revision: the 16-hex revision attribute of the <identity> "
    "or <soul> tag you read, or the newer revision your last memory tool result gave. "
    "Nothing was written."
)


class WriteRequest(BaseModel):
    # The title is the served schema's name; keep it stable.
    model_config = ConfigDict(extra="forbid", strict=True, title="_Write")
    file: Literal["identity", "soul"]
    revision: str = Field(
        pattern=r"^[0-9a-f]{16}$",
        description="The revision of the <identity> or <soul> tag you read, "
        "or the newer one a memory tool result gave you.",
    )
    content: str = Field(max_length=MAX_CONTENT_BYTES)


class AppendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, title="_Append")
    text: str = Field(min_length=1, max_length=MAX_CONTENT_BYTES)


def parse_write(arguments: JsonObject) -> WriteRequest | ToolResult:
    try:
        request = WriteRequest.model_validate(arguments)
    except ValidationError as error:
        if any(detail["loc"] == ("revision",) for detail in error.errors()):
            return ToolResult(_REVISION_USAGE, True)
        return ToolResult(_WRITE_USAGE, True)
    if not request.content.strip():
        return ToolResult("memory_write needs nonempty content. Nothing was written.", True)
    size = len(request.content.encode("utf-8"))
    if size > MAX_CONTENT_BYTES:
        return ToolResult("memory_write content must be at most 64 KB.", True)
    if request.file == "identity" and size > IDENTITY_MAX_BYTES:
        return ToolResult(identity_too_large(size), True)
    return request


def identity_too_large(size: int) -> str:
    """Why an IDENTITY.md over its cap is refused, with both sizes (review-423)."""
    return (
        f"IDENTITY.md must be at most {IDENTITY_MAX_BYTES // 1024} KB; this content is "
        f"{size} bytes. Keep it to a few short lines. Nothing was written."
    )


def card_change(text: str, dry: Applied) -> tuple[LineChange | LineCounts, tuple[str, ...]]:
    """The card's diff and the keys this batch forgets.

    A forgotten entry's line is taken out of the diff: the card shows
    the key and the count only, and the stored presentation never
    carries the text the owner asked to forget. Other removals and
    every addition stay visible for the owner to approve.
    """
    forgotten_keys = tuple(
        row.key for row in dry.rows if row.op == "remove" and row.reason == "forget"
    )
    change = line_change(text, dry.text)
    if not forgotten_keys or not isinstance(change, LineChange):
        return change, forgotten_keys
    lines = text.splitlines()
    hidden = {
        lines[entry.line]
        for entry in parse(text).entries
        if entry.key in forgotten_keys and entry.line < len(lines)
    }
    return (
        LineChange(change.added, tuple(line for line in change.removed if line not in hidden)),
        forgotten_keys,
    )


WRITE_NAMES: dict[str, str] = {"identity": "IDENTITY.md", "soul": "SOUL.md"}
_TOO_LARGE = (
    "This {name} change is too large for the owner to see in full on the approval "
    "card, so nothing was written. Make one small {name} change per memory_write: "
    "add, edit or remove one short line, then write the next change."
)


def scheduled_result(tool: str, arguments: JsonObject | None = None) -> ToolResult:
    """A scheduled run's memory write, refused before any card (task 387).

    The engine hard-refuses every memory write tool in a scheduled run,
    so the step records as ``hard_denied`` under the name its card would
    have carried: the file a ``memory_write`` named, else SOUL.md.
    """
    named = WRITE_NAMES.get(str((arguments or {}).get("file")), "SOUL.md")
    file = named if tool == "memory_write" else "MEMORY.md"
    categories: tuple[ApprovalCategory, ...] = (
        ("memory", "system_settings") if tool == "memory_write" else ("memory",)
    )
    return ToolResult(
        SCHEDULED_REFUSAL,
        True,
        refusal=StepRefusal(
            "hard_denied",
            categories,
            "memory_append" if tool == "memory_append" else "memory_edit",
            ApprovalTitleArgs(file=file),
        ),
    )


def too_large_result(name: str) -> ToolResult:
    """An IDENTITY.md or SOUL.md change too large to show in full on the
    card: refused before any card, and recorded as unshowable (task 387)."""
    return ToolResult(
        _TOO_LARGE.format(name=name),
        True,
        refusal=StepRefusal(
            "unshowable",
            ("memory", "system_settings"),
            "memory_edit",
            ApprovalTitleArgs(file=name),
        ),
    )
