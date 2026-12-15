"""Owner help requests: the run pauses at a step only the owner may pass.

At a login, CAPTCHA or payment step the agent raises a typed help
request instead of passing it. The run waits under the owner-holder
state (``OwnerControl``) until the owner hands control back with
Continue; a disconnect does not resolve it, and a stop, stop-all or
shutdown cancels the wait like an approval wait. Only the kind rides
in the run event and the push: no page text, and nothing the owner
types is stored or logged (the hold tally keeps counts only).
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from secrets import token_hex
from typing import TYPE_CHECKING, Literal

from maxd.live.handoff import OwnerControl

if TYPE_CHECKING:
    from maxd.notify.notifier import PushNotifier

logger = logging.getLogger(__name__)

HelpKind = Literal["login", "captcha", "payment"]
HelpStatus = Literal["continued", "stopped"]


@dataclass(frozen=True, slots=True)
class HelpRequested:
    """The run asked the owner to finish a step in the live view."""

    request_id: str
    kind: HelpKind


@dataclass(frozen=True, slots=True)
class HelpResolved:
    """The owner handed control back (``continued``), or the run ended
    while it waited (``stopped``)."""

    request_id: str
    status: HelpStatus


HelpEvent = HelpRequested | HelpResolved
#: Persist one help event; 0 when the run is already terminal.
RecordHelp = Callable[[str, HelpEvent], int]


@dataclass(frozen=True, slots=True)
class _Pending:
    request_id: str
    waiter: asyncio.Future[HelpStatus]


class HelpBroker:
    """One pending help request per run, woken by the owner's hand-back."""

    #: Set when pushes are on; a missing notifier is the normal test setup.
    notify: "PushNotifier | None" = None

    def __init__(self, control: OwnerControl, record: RecordHelp) -> None:
        self._control = control
        self._record = record
        self._pending: dict[str, _Pending] = {}
        control.on_help_end = self._ended

    async def request(self, run_id: str, conversation_id: str, kind: HelpKind) -> HelpStatus | None:
        """Raise the request and wait. ``None`` when another request
        already waits for this run, or the run has already ended."""
        request_id = token_hex(8)
        if not self._control.request_help(run_id, request_id):
            return None
        pending = _Pending(request_id, asyncio.get_running_loop().create_future())
        self._pending[run_id] = pending
        try:
            try:
                recorded = self._record(run_id, HelpRequested(request_id, kind))
            except Exception as error:
                logger.warning("help_event_failed", extra={"error": type(error).__name__})
                recorded = 0
            if recorded == 0:
                self._control.clear_help(run_id, request_id)
                return None
            if self.notify is not None:
                try:
                    await self.notify.help_needed(request_id, kind, run_id, conversation_id)
                except Exception as error:  # a push never fails the wait
                    logger.warning("help_push_failed", extra={"error": type(error).__name__})
            return await pending.waiter
        except asyncio.CancelledError:
            # Stop, stop-all or shutdown cut the wait short.
            self._control.clear_help(run_id, request_id)
            self._record_resolved(run_id, request_id, "stopped")
            raise
        finally:
            if self._pending.get(run_id) is pending:
                self._pending.pop(run_id, None)

    def _ended(self, run_id: str, request_id: str, status: HelpStatus) -> None:
        """The owner handed back, or the run ended: record, then wake."""
        pending = self._pending.get(run_id)
        if pending is None or pending.request_id != request_id or pending.waiter.done():
            return
        self._record_resolved(run_id, request_id, status)
        pending.waiter.set_result(status)

    def _record_resolved(self, run_id: str, request_id: str, status: HelpStatus) -> None:
        try:
            self._record(run_id, HelpResolved(request_id, status))
        except Exception as error:
            logger.warning("help_event_failed", extra={"error": type(error).__name__})
