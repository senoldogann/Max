"""Private, bounded reply handling for a tracked tool-free provider job."""

from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import ValidationError

from maxd.providers.base import (
    ChatMessage,
    ProviderPrompt,
    StreamEvent,
    TextDelta,
    ToolCall,
    Usage,
)
from maxd.store.conversations import EngineTitleKind

_MAX_OUTPUT = 65_536


@dataclass(frozen=True, slots=True)
class TextJob:
    title: str
    title_kind: EngineTitleKind
    system_prompt: str
    data: str
    commit: Callable[[str], str]

    def prompt(self) -> ProviderPrompt:
        """The job's data as the one user turn, under its own system prompt."""
        return ProviderPrompt([ChatMessage("user", self.data)], self.system_prompt)


class TextJobInvalid(ValueError):
    """The provider's response was rejected without exposing its contents."""


@dataclass(slots=True)
class PrivateReply:
    job: TextJob
    chunks: list[str] = field(default_factory=list)
    size: int = 0

    def keep(self, event: StreamEvent) -> StreamEvent | None:
        if isinstance(event, ToolCall):
            raise TextJobInvalid("This job does not use tools.")
        if isinstance(event, TextDelta):
            self.size += len(event.text)
            if self.size > _MAX_OUTPUT:
                raise TextJobInvalid("The provider reply was too long.")
            self.chunks.append(event.text)
        return event if isinstance(event, Usage) else None

    def finish(self) -> str:
        try:
            return self.job.commit("".join(self.chunks))
        except ValidationError:
            raise TextJobInvalid("The provider did not return valid suggestions.") from None
