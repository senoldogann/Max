"""A tracked provider run that produces text for a bounded internal consumer."""

import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import dataclass

from pydantic import ValidationError

from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    Provider,
    StreamEvent,
    TextDelta,
    ToolCall,
    Usage,
)
from maxd.store import ConversationStore, Run, RunStore

_LOG = logging.getLogger(__name__)
_MAX_OUTPUT = 65_536


@dataclass(frozen=True, slots=True)
class TextJob:
    title: str
    system_prompt: str
    data: str
    commit: Callable[[str], str]


async def _reply(store: RunStore, run: Run, provider: Provider, job: TextJob) -> str | Error:
    chunks: list[str] = []
    size = 0
    history = [ChatMessage("user", job.data)]
    async with aclosing(_events(provider, history, job.system_prompt)) as stream:
        async for event in stream:
            if isinstance(event, Done):
                return "".join(chunks)
            if isinstance(event, Error):
                return Error(event.code, "The provider could not complete this job.")
            if isinstance(event, ToolCall):
                return Error("malformed", "This job does not use tools.")
            if isinstance(event, Usage):
                store.append_event(run.id, event)
            if isinstance(event, TextDelta):
                size += len(event.text)
                if size > _MAX_OUTPUT:
                    return Error("malformed", "The provider reply was too long.")
                chunks.append(event.text)
    return Error("transient", "The provider stopped without finishing.")


async def _events(
    provider: Provider, history: list[ChatMessage], system_prompt: str
) -> AsyncGenerator[StreamEvent]:
    stream = provider.stream(history, system_prompt, None)
    try:
        async for event in stream:
            yield event
    finally:
        if isinstance(stream, AsyncGenerator):
            await stream.aclose()


async def run_text_job(store: RunStore, run: Run, provider: Provider, job: TextJob) -> None:
    """Use the ordinary run, stop and activity records without exposing model JSON."""
    try:
        result = await _reply(store, run, provider, job)
        if isinstance(result, Error):
            outcome = result
        else:
            report = job.commit(result)
            ConversationStore(store.database_path).add_message(
                run.conversation_id, "assistant", report
            )
            outcome = Done()
    except ValidationError:
        outcome = Error("malformed", "The provider did not return valid suggestions.")
    except Exception as error:
        _LOG.error("text_job_failed", extra={"run_id": run.id, "error": type(error).__name__})
        outcome = Error("transient", "Could not finish saving the result.")
    if isinstance(outcome, Error) and outcome.code == "malformed":
        _LOG.warning("text_job_invalid_output", extra={"run_id": run.id})
    store.append_event(run.id, outcome)
    store.finish_run(run.id, "done" if isinstance(outcome, Done) else "error")
