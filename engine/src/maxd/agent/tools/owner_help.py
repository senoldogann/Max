"""Asking the owner to finish a step: the ``request_owner_help`` tool.

At a login, CAPTCHA or payment step the agent may not pass, it raises
a typed help request and waits, paused under the owner-holder state,
until the owner finishes the step in the live view and hands control
back with Continue (task 249).
"""

from typing import cast

from pydantic import BaseModel, ConfigDict, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.live.help import HelpBroker, HelpKind

DESCRIPTION = (
    "Ask the owner to finish a login, CAPTCHA or payment step themselves in the "
    "live view. Never pass it yourself. The run pauses until they hand control "
    "back; then look at the page again before acting."
)


class _RequestOwnerHelp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: HelpKind


class RequestOwnerHelp:
    """The typed tool that pauses the run for the owner's hands."""

    def __init__(self, broker: HelpBroker) -> None:
        self._broker = broker

    def registry(self) -> ToolRegistry:
        spec = ToolSpec(
            "request_owner_help",
            DESCRIPTION,
            cast(JsonObject, _RequestOwnerHelp.model_json_schema()),
        )
        return ToolRegistry(((spec, self.call),))

    async def call(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            payload = _RequestOwnerHelp.model_validate(arguments)
        except ValidationError:
            return ToolResult("A help request needs a kind: login, captcha or payment.", True)
        outcome = await self._broker.request(run.run_id, run.conversation_id, payload.kind)
        match outcome:
            case "continued":
                return ToolResult(
                    "The owner finished the step and handed control back. "
                    "Look at the page again before acting.",
                    False,
                )
            case "stopped":
                return ToolResult("The run ended while waiting for the owner.", True)
            case None:
                return ToolResult(
                    "A help request is already waiting for the owner, or the run ended.",
                    True,
                )
