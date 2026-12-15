"""Search trusted descriptions in the current endpoint's tool registry."""

import re
from collections.abc import Sequence
from typing import cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.dispatch import visible_tool_metadata
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec

_MAX_HITS = 6
_MAX_DESCRIPTION = 240
_STOP_WORDS = frozenset({"a", "an", "and", "can", "for", "how", "i", "in", "of", "on", "the", "to"})


class _Need(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    need: str = Field(min_length=3, max_length=300)


def _words(text: str) -> frozenset[str]:
    return frozenset(re.findall(r"[^\W_]+", text.casefold())) - _STOP_WORDS


def _matches(need: str, specs: Sequence[ToolSpec]) -> list[ToolSpec]:
    words = _words(need)
    needle = need.strip().casefold()
    ranked: list[tuple[bool, int, str, ToolSpec]] = []
    for spec in specs:
        exact = spec.name.casefold() == needle
        names = _words(spec.name)
        score = 4 * len(words & names) + len(words & (_words(spec.description) - names))
        if exact or score:
            ranked.append((not exact, -score, spec.name, spec))
    ranked.sort(key=lambda hit: (hit[0], hit[1], hit[2]))
    return [spec for _, _, _, spec in ranked[:_MAX_HITS]]


def _summary(description: str) -> str:
    flat = " ".join(description.split())
    return flat if len(flat) <= _MAX_DESCRIPTION else flat[: _MAX_DESCRIPTION - 1].rstrip() + "…"


def with_find_help(registry: ToolRegistry) -> ToolRegistry:
    """Add help over this registry's specs, never over another provider or source."""
    spec = ToolSpec(
        "find_help",
        "Find existing Max tools for a need. Returns matching names and descriptions only; "
        "load the chosen tool's schema before calling it. Usual permissions still apply.",
        cast(JsonObject, _Need.model_json_schema()),
    )
    specs = registry.specs

    async def lookup(run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            need = _Need.model_validate(arguments).need.strip()
        except ValidationError:
            return ToolResult("Give find_help one need of 3 to 300 characters.", True)
        if len(need) < 3 or not _words(need):
            return ToolResult("Give find_help a short description of the need.", True)
        offered = tuple(spec for spec in specs if visible_tool_metadata(run, spec.name))
        hits = _matches(need, offered)
        if not hits:
            return ToolResult("No tool in this run matched. Try more specific words.", False)
        lines = ["Matching tool descriptions (usual permissions still apply):"]
        lines.extend(f"- {spec.name}: {_summary(spec.description)}" for spec in hits)
        return ToolResult("\n".join(lines), False)

    return registry.combined(ToolRegistry(((spec, lookup),)))
