"""What the owner reviews before a file change outside the workspace (task 322, F1).

Pure rules. A new file is reviewed as its text; an overwrite, an edit or an
undo as a unified diff of the file's text before and after. The approval
record keeps the review whole; the card shows its added and removed lines,
capped like a memory write's, with a visible truncation marker
(``maxd.approvals.presentation``). A text too large to compare is named by
its sizes and reviewed as the new text.
"""

import difflib
from dataclasses import dataclass
from typing import Literal

#: Larger than this on either side, a change is reviewed as its new text.
DIFF_MAX_BYTES = 1024 * 1024

type ReviewKind = Literal["text", "diff", "too_large"]


@dataclass(frozen=True, slots=True)
class FileReview:
    """The whole text the owner approves, and the lines the card shows."""

    kind: ReviewKind
    body: str
    added: tuple[str, ...]
    removed: tuple[str, ...]


def new_file_review(text: str) -> FileReview:
    return FileReview("text", text, tuple(text.splitlines()), ())


def binary_review(path: str, before: bytes | None, after: bytes) -> FileReview:
    """A binary document's card: its sizes, since its text is not text to show."""
    was = "a new file" if before is None else f"{len(before)} bytes before"
    body = (
        f"{path}: a binary document, {len(after)} bytes after ({was}). "
        "Its text is not shown on this card."
    )
    return FileReview("text", body, (), ())


def _decoded(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def change_review(path: str, before: bytes, after: bytes) -> FileReview:
    """A unified diff of ``before`` to ``after``; their sizes and the new text when too large."""
    if max(len(before), len(after)) > DIFF_MAX_BYTES:
        text = _decoded(after)
        return FileReview(
            "too_large",
            f"Too large to compare ({len(before)} bytes before, {len(after)} after). "
            f"New text:\n{text}",
            tuple(text.splitlines()),
            (),
        )
    lines = tuple(
        difflib.unified_diff(
            _decoded(before).splitlines(),
            _decoded(after).splitlines(),
            fromfile=f"{path} (now)",
            tofile=f"{path} (after)",
            lineterm="",
        )
    )
    body = lines[2:]
    added = tuple(line[1:] for line in body if line.startswith("+"))
    removed = tuple(line[1:] for line in body if line.startswith("-"))
    return FileReview("diff", "\n".join(lines), added, removed)
