"""Small helpers the goal and schedule tools share."""

import json
from secrets import token_hex
from typing import cast

from pydantic import BaseModel, ValidationError

from maxd.agent.tools.registry import JsonObject, ToolSpec


def model_spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def wrapped(kind: str, payload: object) -> str:
    """Stored rows as data, fenced with a per-call nonce."""
    text = json.dumps(payload, ensure_ascii=False).replace("<", r"\u003c")
    marker = token_hex(8)
    return f'<{kind}_data nonce="{marker}">\n{text}\n</{kind}_data nonce="{marker}">'


def first_error(error: ValidationError) -> str:
    return str(error.errors(include_url=False)[0]["msg"])
