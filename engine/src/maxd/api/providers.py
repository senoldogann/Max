"""Provider model listing (task 629): cached until ``refresh=true``; errors answer 502."""

import httpx
from fastapi import APIRouter, HTTPException

from maxd import provider_models
from maxd.provider_models import ModelOption, ProviderModelsUnavailable
from maxd.providers.secrets import SecretReadError, Secrets
from maxd.response_model import ResponseModel

_cache: dict[str, tuple[ModelOption, ...]] = {}


class ProviderModelOut(ResponseModel):
    id: str
    display_name: str
    efforts: list[str]
    hint: str


async def _models_for(provider_id: str, refresh: bool) -> tuple[ModelOption, ...]:
    if provider_id not in ("claude-subscription", "opencode-go"):
        raise HTTPException(404, f"Unknown provider {provider_id}")
    if not refresh and provider_id in _cache:
        return _cache[provider_id]
    if provider_id == "claude-subscription":
        models = provider_models.CLAUDE_MODELS
    else:
        try:
            key = await Secrets.system().get("opencode_go", "MAX_OPENCODE_GO_KEY")
        except SecretReadError as error:
            raise ProviderModelsUnavailable(provider_id, "no API key is readable") from error
        if not key:
            raise ProviderModelsUnavailable(provider_id, "no API key is saved")
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            models = await provider_models.opencode_go_models(client, key)
    _cache[provider_id] = models
    return models


def register_provider_models(router: APIRouter) -> None:
    """Register ``GET /v1/providers/{provider_id}/models`` on a protected router."""

    @router.get(
        "/v1/providers/{provider_id}/models",
        openapi_extra={"x-max-requires-capability": "provider_models"},
    )
    async def provider_models_route(
        provider_id: str, refresh: bool = False
    ) -> list[ProviderModelOut]:
        try:
            models = await _models_for(provider_id, refresh)
        except ProviderModelsUnavailable as error:
            raise HTTPException(502, str(error)) from error
        return [ProviderModelOut.model_validate(model, from_attributes=True) for model in models]
