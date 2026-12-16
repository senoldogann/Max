"""Revalidate persisted diagnostic lines before exporting, even if a file was edited."""

import json
from dataclasses import asdict
from math import isfinite
from typing import cast
from uuid import UUID

from pydantic import TypeAdapter, ValidationError

from maxd.diagnostics.lines import LINES, DiagnosticsLine
from maxd.diagnostics.projection import route_value
from maxd.json_types import JsonObject
from maxd.problem_reports import UTCStamp

_TIMESTAMP = TypeAdapter(UTCStamp)
_PROVIDERS = frozenset({"claude-subscription", "opencode-go", "scripted"})
_MODELS = frozenset({"custom", "haiku", "sonnet", "opus"})


# Construct the kind names from the writer rather than letting an input row
# pick the dataclass of a different line. Unknown fields never reach asdict.
def _kind_name(cls: type[DiagnosticsLine]) -> str:
    name = cls.__name__
    return "".join(f"_{c.lower()}" if c.isupper() else c for c in name).lstrip("_")


_LINES = {_kind_name(cls): TypeAdapter[DiagnosticsLine](cls) for cls in LINES}


def _id(value: str, as_hex: bool) -> str:
    parsed = UUID(value)
    return parsed.hex if as_hex else str(parsed)


def project_sink_line(
    raw: JsonObject, routes: frozenset[str], builtin_tools: frozenset[str]
) -> JsonObject | None:
    """Only known payloads; sanitize string-like aliases not checked by the writer type."""
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in _LINES:
        return None
    try:
        at = _TIMESTAMP.validate_python(raw.get("at")).isoformat()
        line = _LINES[kind].validate_json(json.dumps(raw), strict=True)
        result = cast(JsonObject, asdict(line))
        run_id = result.get("run_id")
        if isinstance(run_id, str):
            result["run_id"] = _id(run_id, True)
        request_id = result.get("request_id")
        if isinstance(request_id, str):
            result["request_id"] = _id(request_id, False)
    except (ValidationError, ValueError):
        return None

    for value in result.values():
        if isinstance(value, float) and not isfinite(value):
            return None
    if isinstance(route := result.get("route"), str):
        result["route"] = route_value(route, routes)
    if isinstance(tool := result.get("tool"), str) and tool not in builtin_tools:
        result["tool"] = "external"
    if isinstance(provider := result.get("provider"), str) and provider not in _PROVIDERS:
        result["provider"] = "<other>"
    if isinstance(model := result.get("model"), str) and model not in _MODELS:
        result["model"] = "custom"
    return {"at": at, "kind": kind, **result}
