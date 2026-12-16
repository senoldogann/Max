"""The desktop tools' result notes (task 609): path notes rebuilt from
fixed text and plain tokens, and what a batch did to the front app.

Split from :mod:`maxd.agent.tools.desktop` to keep it under 400 lines.
"""

import asyncio
import re
from collections.abc import Awaitable

#: A team, version or refusal code may reach the prompt only as one plain
#: token; anything else in a path note is driver/signature text and the
#: note sits before the untrusted fence (task 609 review finding 8).
_SAFE_TOKEN = re.compile(r"[A-Za-z0-9._-]{1,32}\Z")
_FIXED_DETAILS = (
    "accessibility; owner keeps pointer and focus",
    "background, owner keeps pointer and focus",
    "owner returned before the step was sent",
    "background driver off",
    "cua-driver could not start",
    "not installed",
    "owner away",
    "owner present",
    "background",
    "no cua-driver",
)


def _safe_token(value: str) -> str:
    return value if _SAFE_TOKEN.fullmatch(value) else "unrecognized"


def safe_path_note(note: str) -> str:
    """A path note rebuilt from fixed text and sanitized tokens only:
    team/version/code come from the driver binary and its signature, so
    nothing of the raw note reaches the prompt verbatim."""
    match = re.match(r"Path: (ax|cua|real|pid)\b", note)
    if match is None:
        return "Path: unrecognized"
    found = sorted((note.index(p), -len(p), p) for p in _FIXED_DETAILS if p in note)
    details: list[str] = []
    for _, _, phrase in found:
        details = [kept for kept in details if kept not in phrase]
        if not any(phrase in kept for kept in details):
            details.append(phrase)
    if refused := re.search(r"cua-driver refused: ([^\s);,]+)", note):
        details.append(f"cua-driver refused: {_safe_token(refused.group(1))}")
    if "is not signed by Cua AI" in note:
        details.append("cua-driver is not signed by Cua AI")
    if team := re.search(r"(?:its team is|; team) ([^\s);,]+)", note):
        details.append(f"team {_safe_token(team.group(1))}")
    if version := re.search(r"cua-driver ([^\s);,]+) is installed", note):
        details.append(f"cua-driver {_safe_token(version.group(1))} is installed")
    if key := re.search(r"key '([^']*)' is not named by cua-driver", note):
        details.append(f"key {_safe_token(key.group(1))} is not named by cua-driver")
    explained = any(
        marker in note
        for marker in (
            "background driver off",
            "not installed",
            "is not signed",
            "team ",
            "could not start",
        )
    )
    if "no cua-driver:" in note and not explained and "no cua-driver" in details:
        details[details.index("no cua-driver")] = "no cua-driver: unrecognized"
    suffix = f" ({'; '.join(details)})" if details else ""
    return f"Path: {match.group(1)}{suffix}"


def focus_note(focused: str | None, restored: str | None) -> str | None:
    """What a batch did to the front app, for the model.

    ``focused`` is the app a focus step brought forward; ``restored`` the
    app put back in front afterwards, also after input that brought its
    target forward while Max was in front (task 208).
    """
    if focused is None:
        return None if restored is None else f"Focus: {restored} is in front again."
    if restored is None:
        return f"Focus: {focused} is in front now."
    return f"Focus: {focused} came to the front for this step; {restored} is in front again."


def join_notes(path_notes: list[str], focus_note_text: str | None) -> str | None:
    notes = [*path_notes, *([focus_note_text] if focus_note_text else [])]
    return " ".join(notes) if notes else None


async def finish_shielded(restore: Awaitable[object]) -> None:
    """Restore focus while the batch task is being cancelled (finding 17):
    shielded, and awaited through further cancellations."""
    task = asyncio.ensure_future(restore)
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.done():
                break
