"""Mark the conversation tainted when an untrusted tool result enters it."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable

from maxd.agent.run_context import RunContext
from maxd.agent.taint import taints_conversation
from maxd.agent.tools.registry import Handler, JsonObject, ToolResult
from maxd.agent.tools.untrusted import UntrustedContentHook
from maxd.store.conversation_taint import ConversationTaintStore, RunMissingError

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
    When the latch already knows the flag is stored, no write happens.
    """
    run.taint.mark()
    if run.taint.is_stored():
        return
    await asyncio.to_thread(store.mark_run, run.run_id)
    run.taint.mark_stored()


def tainting(store: ConversationTaintStore) -> Callable[[str, Handler], Handler]:
    """A ``ToolRegistry.wrapped`` hook: tainting tools mark before they run.

    The mark lands before the handler is called, so an exception inside
    the handler (or an error result, which can quote the page) cannot
    skip it. When the flag cannot be stored, the handler does not run
    at all: no untrusted result enters unmarked, and no side effect of
    an untrusted tool happens unrecorded. The call runs inside the
    latch's snapshot, so the gate can still tell taint that predates
    this call from this call's own mark (``web_fetch``, task 358).
    """

    def wrap(name: str, handler: Handler) -> Handler:
        if not taints_conversation(name):
            return handler

        async def call(run: RunContext, arguments: JsonObject) -> ToolResult:
            with run.taint.call_snapshot():
                try:
                    await mark_tainted(store, run)
                except (sqlite3.Error, OSError, RunMissingError) as error:
                    logger.error(
                        "taint_store_failed",
                        extra={
                            "run_id": run.run_id,
                            "tool": name,
                            "error": type(error).__name__,
                        },
                    )
                    return ToolResult(WITHHELD, True)
                return await handler(run, arguments)

        return call

    return wrap


def untrusted_mark(store: ConversationTaintStore) -> UntrustedContentHook:
    """The ``UntrustedContentHook`` a tool awaits before it returns outside text.

    It sets the same mark as the registry wrapper; when the wrapper already
    stored it, only the latch is touched. A failure raises, so the tool
    withholds its result.
    """

    async def mark(run: RunContext, tool: str) -> None:
        del tool
        await mark_tainted(store, run)

    return mark
