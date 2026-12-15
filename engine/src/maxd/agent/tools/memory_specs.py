"""The memory tools' schemas: the names and descriptions the model reads.

Split out of ``memory`` so that file stays under the size rule.
"""

from typing import cast

from pydantic import BaseModel

from maxd.agent.tools.memory_edit import AppendRequest, EditRequest, WriteRequest
from maxd.agent.tools.registry import JsonObject, ToolSpec


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def memory_specs() -> tuple[ToolSpec, ToolSpec, ToolSpec]:
    """``memory_write``, ``memory_edit`` and ``memory_append``, in that order."""
    return (
        _spec(
            "memory_write",
            "Replace SOUL.md with new nonempty Markdown content, at most "
            "64 KB. Pass the revision you last read; if the file changed "
            "since, nothing is written and you get its current text to "
            "read again. Make one small change per write: the owner must "
            "see all of it. For MEMORY.md use memory_edit.",
            WriteRequest,
        ),
        _spec(
            "memory_edit",
            "Change MEMORY.md by keyed ops: at most 5, all-or-nothing. "
            "add {section, key, text, source}, update {key, text, "
            "source}, move {key, section}, remove {key, reason}. "
            "Sections: About you, Preferences, People, Projects, "
            "Routines, How-to, Lessons. Text is one line, at most 240 "
            "characters, in the owner's language; keys are short "
            "readable slugs. Never store secrets, temporary facts, or "
            "anything the owner did not say or the work did not verify.",
            EditRequest,
        ),
        _spec(
            "memory_append",
            "Save one lasting fact or preference the owner told you, in "
            "Preferences. Prefer memory_edit; never store secrets.",
            AppendRequest,
        ),
    )
