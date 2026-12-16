"""Byte caps on the prompt copies of MEMORY.md (16 KiB) and IDENTITY.md (8 KiB).

Only the prompt copy is cut; the files on disk keep every byte."""

from maxd.memory.files import IDENTITY_MAX_BYTES, MEMORY_BUDGET_BYTES

__all__ = ["cap_identity_text", "cap_memory_text"]


def _cut_bytes(text: str, limit: int) -> str:
    """``text`` cut to at most ``limit`` UTF-8 bytes, on a line boundary
    when the kept part holds one."""
    kept = text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")
    head, separator, _ = kept.rpartition("\n")
    return head if separator else kept


def _tail_bytes(text: str, limit: int) -> str:
    """The last ``limit`` UTF-8 bytes of ``text``, starting on a line
    boundary when the kept part holds one."""
    kept = text.encode("utf-8")[-limit:].decode("utf-8", errors="ignore")
    _, separator, tail = kept.partition("\n")
    return tail if separator else kept


def _cap_text(text: str, budget: int, name: str, budget_label: str) -> str:
    """``text`` stripped and, when over ``budget`` UTF-8 bytes, cut to the
    first 75% and the last 25% of the budget on line boundaries, with a
    marker naming the omitted byte count; the whole copy, marker included,
    fits the budget."""
    stripped = text.strip()
    data = stripped.encode("utf-8")
    if len(data) <= budget:
        return stripped
    marker = f"[... {{omitted}} bytes of {name} omitted: over the {budget_label} prompt budget ...]"
    room = budget - len(marker.format(omitted=len(data)).encode("utf-8")) - 2
    head = _cut_bytes(stripped, room * 3 // 4)
    tail = _tail_bytes(stripped, room - room * 3 // 4)
    omitted = len(data) - len(head.encode("utf-8")) - len(tail.encode("utf-8"))
    return f"{head}\n{marker.format(omitted=omitted)}\n{tail}"


def cap_memory_text(text: str) -> str:
    """MEMORY.md's prompt copy, capped at the 16 KiB budget.

    Under budget the text is returned as it is. Over it, the first
    75% and the last 25% of the budget stay, cut on line boundaries,
    with a marker naming the omitted byte count; the whole copy,
    marker included, fits the budget. Only the prompt copy is cut:
    the file keeps every byte, and a whole-file write is handed the
    full text first (see the memory tools).
    """
    return _cap_text(text, MEMORY_BUDGET_BYTES, "MEMORY.md", "16 KiB")


def cap_identity_text(text: str) -> str:
    """IDENTITY.md's prompt copy, capped at its 8 KiB write limit.

    Writes through Max and the apps are refused past the limit, so only a
    hand edit on disk can grow the file further; that copy is cut the same
    way MEMORY.md's is, and the file keeps every byte."""
    return _cap_text(text, IDENTITY_MAX_BYTES, "IDENTITY.md", "8 KiB")
