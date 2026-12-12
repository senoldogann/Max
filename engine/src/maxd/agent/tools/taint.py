"""Mark the conversation tainted when an untrusted tool result enters it."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable

from maxd.agent.run_context import RunContext
from maxd.agent.taint import taints_conversation
from maxd.agent.tools.registry import Handler, JsonObject, ToolResult
from maxd.store.conversation_taint import ConversationTaintStore

logger = logging.getLogger(__name__)

#: What the model reads when the taint could not be stored: the untrusted
#: result is withheld rather than let in unmarked.
WITHHELD = (
    "error [taint_unrecorded] The result could not be recorded safely, so it was withheld. "
    "Do not retry this or an equivalent action."
)


async def mark_tainted(store: ConversationTaintStore, run: RunContext) -> None:
    """Set the run's latch, then store the flag for later runs.

    The latch goes first, so a store failure still leaves this run tainted.
    """
    run.taint.mark()
    await asyncio.to_thread(store.mark_run, run.run_id)


def tainting(store: ConversationTaintStore) -> Callable[[str, Handler], Handler]:
    """A ``ToolRegistry.wrapped`` hook: tainting tools mark before they return.

    Every result of a tainting tool marks, errors included, since an error
    can quote the page; the mark lands before the model sees the result.
    """

    def wrap(name: str, handler: Handler) -> Handler:
        if not taints_conversation(name):
            return handler

        async def call(run: RunContext, arguments: JsonObject) -> ToolResult:
            result = await handler(run, arguments)
            try:
                await mark_tainted(store, run)
            except (sqlite3.Error, OSError) as error:
                logger.error(
                    "taint_store_failed",
                    extra={"run_id": run.run_id, "tool": name, "error": type(error).__name__},
                )
                return ToolResult(WITHHELD, True)
            return result

        return call

    return wrap
