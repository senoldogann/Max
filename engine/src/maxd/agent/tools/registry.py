"""The typed, provider-independent tool definitions."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from maxd.agent.run_context import RunContext
from maxd.step_refused import StepRefusal
from maxd.tool_steps import ToolStepError

type JsonValue = bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None
type JsonObject = dict[str, JsonValue]
type Handler = Callable[[RunContext, JsonObject], Awaitable[ToolResult]]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    input_schema: JsonObject
    validates: Callable[[JsonObject], bool] | None = None


@dataclass(frozen=True, slots=True)
class ToolImage:
    """One image the model can see: encoded bytes and their media type."""

    data: bytes
    mime_type: Literal["image/jpeg", "image/png"]


@dataclass(frozen=True, slots=True)
class ToolResult:
    text: str
    is_error: bool
    # Images the model can see, in order: the MCP server renders each as an
    # image block after the text. Empty for text-only results.
    images: tuple[ToolImage, ...] = ()
    #: Why this step was refused before any card, when it was (task 387):
    #: the registry wrapper records it as a ``step_refused`` run event.
    #: ``None`` for an ordinary result or failure, and for a refusal the
    #: resolved card or the run's end already accounts for.
    refusal: StepRefusal | None = None
    #: The tool is still waiting on something outside the run (task 339
    #: review): a background job still running, a text code not arrived
    #: yet. The progress watchdog never counts such a result as a repeat.
    pending: bool = False
    #: A bounded cause for a failed call, recorded on its step and diagnostics;
    #: never sent to the model and never the query or other free text.
    error_code: ToolStepError | None = None


class ToolRegistry:
    def __init__(self, entries: Sequence[tuple[ToolSpec, Handler]]) -> None:
        self.specs = tuple(spec for spec, _ in entries)
        self._handlers = {spec.name: handler for spec, handler in entries}
        if len(self._handlers) != len(self.specs):
            raise ValueError("duplicate Max tool name")

    def combined(self, other: "ToolRegistry") -> "ToolRegistry":
        entries = [
            (spec, registry._handlers[spec.name])
            for registry in (self, other)
            for spec in registry.specs
        ]
        return ToolRegistry(entries)

    def restricted(self, allowed: frozenset[str]) -> "ToolRegistry":
        """A positive subset of the original, already guarded handlers."""
        return ToolRegistry(
            [
                (spec, self._handlers[spec.name])
                for spec in self.specs
                if spec.name in allowed and spec.validates is not None
            ]
        )

    def wrapped(self, wrap: Callable[[str, Handler], Handler]) -> "ToolRegistry":
        """The same tools, each handler replaced by ``wrap(name, handler)``."""
        return ToolRegistry(
            [(spec, wrap(spec.name, self._handlers[spec.name])) for spec in self.specs]
        )

    async def call(self, run: RunContext, name: str, arguments: JsonObject) -> ToolResult:
        handler = self._handlers.get(name)
        if handler is None:
            return ToolResult("Unknown Max tool.", True)
        result = await handler(run, arguments)
        # A run that filled a secret redacts it out of every result that
        # reaches the model, for the rest of the run (task 310): the value
        # may have leaked into the page the tool just read (its text, its
        # URL, its title, an error), and the tool itself cannot know.
        return replace(result, text=run.activity.redact(result.text))
