"""Provider model lists: Claude's pinned table and OpenCode Go's endpoint (task 629)."""

from dataclasses import dataclass
from typing import Literal, cast

import httpx

from maxd.json_types import JsonObject, JsonValue
from maxd.model_choice import valid_model

EffortLevel = Literal["default", "low", "medium", "high", "xhigh", "max"]
ModelHint = Literal["strongest", "balanced", "fastest"]
_GO = "opencode-go"
GO_MODELS_URL = "https://opencode.ai/inference/go/openai/v1/models"
_FULL: tuple[EffortLevel, ...] = ("default", "low", "medium", "high", "xhigh", "max")


@dataclass(frozen=True, slots=True)
class ModelOption:
    id: str
    display_name: str
    efforts: tuple[EffortLevel, ...]
    hint: ModelHint


class ProviderModelsUnavailable(RuntimeError):
    def __init__(self, provider: str, reason: str) -> None:
        super().__init__(f"{provider} could not list its models: {reason}")


#: Pinned to Claude Code CLI 2.1: alias ids and the effort levels each accepts.
CLAUDE_MODELS: tuple[ModelOption, ...] = (
    ModelOption("opus", "Opus", _FULL, "strongest"),
    ModelOption("sonnet", "Sonnet", _FULL, "balanced"),
    ModelOption("haiku", "Haiku", ("default", "low", "medium", "high"), "fastest"),
)


def parse_go_models(document: JsonValue) -> tuple[ModelOption, ...]:
    data = cast(JsonObject, document).get("data") if isinstance(document, dict) else None
    if not isinstance(data, list):
        raise ProviderModelsUnavailable(_GO, "no model list")
    options: list[ModelOption] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        row_obj = cast(JsonObject, row)
        model_id = row_obj.get("id")
        if not isinstance(model_id, str) or not model_id or not valid_model(model_id):
            continue
        name = row_obj.get("display_name")
        display = name if isinstance(name, str) and name.strip() else model_id
        lowered = model_id.lower()
        fast = any(word in lowered for word in ("flash", "fast", "mini", "lite"))
        strong = any(word in lowered for word in ("pro", "max", "opus", "ultra"))
        hint: ModelHint = "fastest" if fast else "strongest" if strong else "balanced"
        options.append(ModelOption(model_id, display, ("default", "low", "medium", "high"), hint))
    if not options:
        raise ProviderModelsUnavailable(_GO, "no model listed")
    return tuple(options)


async def opencode_go_models(client: httpx.AsyncClient, key: str) -> tuple[ModelOption, ...]:
    try:
        response = await client.get(GO_MODELS_URL, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as error:
        raise ProviderModelsUnavailable(_GO, type(error).__name__) from error
    if response.status_code != 200:
        raise ProviderModelsUnavailable(_GO, f"HTTP {response.status_code}")
    try:
        document: JsonValue = response.json()
    except ValueError as error:
        raise ProviderModelsUnavailable(_GO, "no JSON") from error
    return parse_go_models(document)
