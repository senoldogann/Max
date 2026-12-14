"""One event-loop broker for pending interactive approvals."""

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from maxd.approvals.types import (
    Approval,
    ApprovalCategory,
    ApprovalOpenRefusal,
    ApprovalRequest,
    ApprovalResolution,
)
from maxd.store.approvals import ApprovalStore
from maxd.store.device_proof import DeviceProof

if TYPE_CHECKING:
    from maxd.notify.notifier import PushNotifier

APPROVAL_TIMEOUT_SECONDS = 600.0


@dataclass(frozen=True, slots=True)
class _Pending:
    run_id: str
    deadline: float
    waiter: asyncio.Future[ApprovalResolution]
    loop: asyncio.AbstractEventLoop


def _wake_expired(waiter: asyncio.Future[ApprovalResolution]) -> None:
    if not waiter.done():
        waiter.set_result("expired")


class ApprovalBroker:
    #: Set when pushes are on; a missing notifier is the normal test setup.
    notify: "PushNotifier | None" = None

    def __init__(self, store: ApprovalStore, timeout: float) -> None:
        self.store = store
        self._timeout = timeout
        self._pending: dict[str, _Pending] = {}
        #: The device's request id for a run's last decision, until its gate reads it.
        self._decision_requests: dict[str, str] = {}

    @property
    def timeout_seconds(self) -> float:
        """How long one approval waits before it expires; pushes expire with it."""
        return self._timeout

    async def request(self, request: ApprovalRequest) -> ApprovalResolution | ApprovalOpenRefusal:
        """The card's resolution, or why no card opened (task 424)."""
        approval, refusal = self.store.try_open(request)
        if approval is None:
            return refusal if refusal is not None else "not_running"
        loop = asyncio.get_running_loop()
        pending = _Pending(request.run_id, loop.time() + self._timeout, loop.create_future(), loop)
        self._pending[approval.id] = pending
        # The row committed before this waiter registered, so a Block, the
        # run ending or a fast decision in that window resolved the card
        # without finding a waiter to wake; answer with that resolution
        # instead of waiting out the timeout (task 424).
        settled = self.store.status_of(approval.id)
        if settled != "pending":
            self._pending.pop(approval.id, None)
            return settled if settled is not None else "expired"
        try:
            async with asyncio.timeout_at(pending.deadline):
                if self.notify is not None:
                    # Tell the phone once, inside the deadline and the
                    # cleanup below: a failed push never leaves a pending
                    # card nobody is waiting on.
                    await self.notify.approval_needed(approval)
                return await pending.waiter
        except TimeoutError:
            self.store.expire(approval.id)
            return "expired"
        except asyncio.CancelledError:
            self.store.expire(approval.id)
            raise
        except Exception:
            self.store.expire(approval.id)
            raise
        finally:
            self._pending.pop(approval.id, None)

    def take_decision_request(self, run_id: str) -> str | None:
        """The request id the device's decision carried, once."""
        return self._decision_requests.pop(run_id, None)

    def note_decision_request(self, approval_id: str, request_id: str | None) -> None:
        """Keep the device's request id for the decision this route is about to make."""
        pending = self._pending.get(approval_id)
        if pending is not None and request_id is not None:
            self._decision_requests[pending.run_id] = request_id

    def decide(
        self,
        approval_id: str,
        allow: bool,
        device_id: int,
        proof: DeviceProof | None,
    ) -> Approval | None:
        pending = self._pending.get(approval_id)
        if pending is None or pending.waiter.done():
            return None
        if asyncio.get_running_loop().time() >= pending.deadline:
            self.store.expire(approval_id)
            pending.waiter.set_result("expired")
            return None
        decision = self.store.decide(approval_id, allow, device_id, proof)
        if decision is not None:
            pending.waiter.set_result("allowed" if allow else "denied")
        return decision

    def expire_category(self, category: ApprovalCategory) -> None:
        """Expire pending cards in ``category`` and wake their waiters.

        Called after a policy change to Block, possibly from a worker
        thread (the policy route), so waiters wake on their own loop.
        The store expiry is already committed; the gate then refuses
        instead of dispatching.
        """
        for approval_id in self.store.expire_category(category):
            pending = self._pending.get(approval_id)
            if pending is not None and not pending.waiter.done():
                pending.loop.call_soon_threadsafe(_wake_expired, pending.waiter)

    def end_run(self, run_id: str) -> None:
        try:
            self.store.expire_run(run_id)
        finally:
            for pending in tuple(self._pending.values()):
                if pending.run_id == run_id:
                    pending.waiter.cancel()
