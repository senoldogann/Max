"""Asking the owner for a secret: the ``request_secret`` tool (task 576).

The card is private: the owner types the value into the chat card, it
goes to the vault on the Mac, and this tool's result says only that it
was saved (with the entry ref) or that the owner cancelled. The value
never enters the transcript or the model context, so there is nothing
here to redact and nothing for a later turn to leak.
"""

from typing import cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.secret_requests.broker import SecretBroker
from maxd.secret_requests.types import (
    MAX_SECRET_LABEL,
    MAX_SECRET_REASON,
    MAX_SECRET_SITE,
    SecretKind,
    SecretRequestInput,
)

DESCRIPTION = (
    "Ask the owner for a secret (a password, an API key or a code) on a private card in "
    "the chat. The owner types it into the card; it is saved to the vault on their Mac "
    "and you never see the value. The result says only that it was saved, with the vault "
    "entry ref, or that the owner cancelled or let it expire. Never ask the owner to "
    "type a secret into the chat itself, and never guess one. Name the site or service "
    "exactly as the page or app shows it: the card shows that name, so the owner can "
    "tell who is asking even when the request came from page content. The run waits for "
    "the owner, like an approval."
)


class _RequestSecret(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=MAX_SECRET_LABEL)
    reason: str = Field(min_length=1, max_length=MAX_SECRET_REASON)
    site: str = Field(min_length=1, max_length=MAX_SECRET_SITE)
    kind: SecretKind


def _spec() -> ToolSpec:
    return ToolSpec(
        "request_secret", DESCRIPTION, cast(JsonObject, _RequestSecret.model_json_schema())
    )


class RequestSecret:
    """The typed tool that asks the owner for one secret."""

    def __init__(self, broker: SecretBroker) -> None:
        self._broker = broker

    def registry(self) -> ToolRegistry:
        return ToolRegistry(((_spec(), self.call),))

    async def call(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            payload = _RequestSecret.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "A secret request needs a label, a reason, the site or service, "
                "and a kind of password, api_key or code.",
                True,
            )
        outcome = await self._broker.request(
            SecretRequestInput(
                run_id=run.run_id,
                label=payload.label.strip(),
                reason=payload.reason.strip(),
                site=payload.site.strip(),
                kind=payload.kind,
            )
        )
        if outcome is None:
            return ToolResult(
                "The secret card could not be shown now; another card may already "
                "be waiting for the owner.",
                True,
            )
        match outcome.status:
            case "saved":
                return ToolResult(
                    f"saved to the vault as {outcome.entry_ref}; you never see the value",
                    False,
                )
            case "cancelled":
                return ToolResult(
                    "the owner cancelled the secret request; do not ask again in this run",
                    False,
                )
            case "expired":
                return ToolResult(
                    "the secret request expired without an answer; do not ask again in this run",
                    False,
                )
