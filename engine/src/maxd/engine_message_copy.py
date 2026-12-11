"""Identify the fixed owner-facing text of an internal job, never user or model text."""

from typing import Literal

from maxd.memory.consolidation import PROMPT as TIDY_PROMPT

IDEAS_PROMPT = "Generate ideas"
IDEAS_READY = "Ideas are ready to review."

EngineMessageKind = Literal["ideas_prompt", "ideas_ready", "memory_tidy_prompt"]


def engine_message_kind(
    title_kind: str, position: int, role: str | None, text: str | None
) -> EngineMessageKind | None:
    """Only the original job's prompt and fixed reply get presentation hints."""
    match title_kind, position, role, text:
        case "ideas", 1, "user", _ if text == IDEAS_PROMPT:
            return "ideas_prompt"
        case "ideas", 2, "assistant", _ if text == IDEAS_READY:
            return "ideas_ready"
        case "memory_tidy", 1, "user", _ if text == TIDY_PROMPT:
            return "memory_tidy_prompt"
        case _:
            return None
