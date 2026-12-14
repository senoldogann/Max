"""One event-loop broker for pending interactive approvals."""

import asyncio
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from uuid import uuid4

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
        # Register the waiter before opening the card: opening is a
        # database write in a thread, so a locked database waits
        # there, not on the loop (task 397), and the pending row can
        # be visible through the API while the open is still in
        # flight, and a decision, category expiry or run end landing
        # then must find the waiter instead of being refused or lost.
        # The id is minted here so registration can precede the row.
        loop = asyncio.get_running_loop()
        approval_id = uuid4().hex
        # No deadline while the card opens, as before task 397: the
        # timeout starts once the card is open, so a decision landing
        # during the open is never late for a card just appearing.
        pending = _Pending(request.run_id, float("inf"), loop.create_future(), loop)
        self._pending[approval_id] = pending
        try:
            approval, refusal = await self._open(approval_id, request)
            if approval is None:
                return refusal if refusal is not None else "not_running"
            if not pending.waiter.done():
                # The row can settle while it opens without waking the
                # waiter: a run ending writes its terminal row and
                # expires the card in that transaction, before
                # ``end_run`` runs. Answer with that resolution instead
                # of waiting out the timeout (task 424). The read runs
                # in a thread, like the open (task 397).
                try:
                    settled = await asyncio.to_thread(self.store.status_of, approval_id)
                except asyncio.CancelledError:
                    await self._expire_after_cancel(approval_id)
                    raise
                if settled != "pending":
                    return settled if settled is not None else "expired"
            pending = replace(pending, deadline=loop.time() + self._timeout)
            self._pending[approval_id] = pending
            try:
                async with asyncio.timeout_at(pending.deadline):
                    if self.notify is not None and not pending.waiter.done():
                        # Tell the phone once, inside the deadline and
                        # the cleanup below: a failed push never leaves
                        # a pending card nobody is waiting on. A waiter
                        # already resolved during the open needs no push.
                        await self.notify.approval_needed(approval)
                    return await pending.waiter
            except TimeoutError:
                await asyncio.to_thread(self.store.expire, approval_id)
                return "expired"
            except asyncio.CancelledError:
                await self._expire_after_cancel(approval_id)
                raise
            except Exception:
                await asyncio.to_thread(self.store.expire, approval_id)
                raise
        finally:
            self._pending.pop(approval_id, None)

    async def _open(
        self, approval_id: str, request: ApprovalRequest
    ) -> tuple[Approval | None, ApprovalOpenRefusal | None]:
        """Open the card in a thread; a cancel mid-open expires what opened."""
        opening = asyncio.ensure_future(
            asyncio.to_thread(self.store.try_open, request, approval_id)
        )
        try:
            return await asyncio.shield(opening)
        except asyncio.CancelledError:
            # The open still lands in its thread; wait it out (repeated
            # cancels re-enter the wait) and expire what it opened, so
            # no card is orphaned by the cancellation.
            while not opening.done():
                try:
                    await asyncio.shield(opening)
                except asyncio.CancelledError:
                    continue
            if opening.exception() is None:
                approval, _refusal = opening.result()
                if approval is not None:
                    await self._expire_after_cancel(approval.id)
            raise

    async def _expire_after_cancel(self, approval_id: str) -> None:
        """Expire the card off the loop, before the cancel propagates.

        The card must be expired by the time the caller sees the
        cancellation, as it was when the expiry ran inline. The expiry
        runs in a thread; repeated cancels (a task group tearing the
        handler down) only re-enter the wait, they do not abandon it.
        """
        expiring = asyncio.ensure_future(asyncio.to_thread(self.store.expire, approval_id))
        while not expiring.done():
            try:
                await asyncio.shield(expiring)
            except asyncio.CancelledError:
                continue

    def waiting(self, run_id: str) -> bool:
        """Whether ``run_id`` is waiting on an approval decision right now.

        The silence watch reads this: an approval wait is the owner
        thinking, not the run stalling, so it never counts as silence.
        """
        return any(pending.run_id == run_id for pending in self._pending.values())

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
