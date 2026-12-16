"""One event-loop broker for pending interactive approvals."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from uuid import uuid4

from maxd.approvals.types import (
    Approval,
    ApprovalCategory,
    ApprovalOpenRefusal,
    ApprovalRequest,
    ApprovalResolution,
    ApprovalScope,
    ScopeNotOfferedError,
)
from maxd.store.approvals import ApprovalStore
from maxd.store.device_proof import DeviceProof
from maxd.teardown import finish_teardown

if TYPE_CHECKING:
    from maxd.notify.notifier import PushNotifier

APPROVAL_TIMEOUT_SECONDS = 600.0
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Pending:
    run_id: str
    deadline: float
    waiter: asyncio.Future[ApprovalResolution]
    loop: asyncio.AbstractEventLoop
    finished: asyncio.Future[None]
    listening: bool = False


@dataclass(frozen=True, slots=True)
class ApprovalAnswer:
    """What a card came back with, and the request that decided it.

    ``resolution`` is ``None`` when the store refused to open a card,
    and ``refusal`` then says why (task 424). ``request_id`` is the
    device request that made the decision, kept only once a decision
    exists, so the gate's line can join to it.
    """

    resolution: ApprovalResolution | None
    refusal: ApprovalOpenRefusal | None = None
    request_id: str | None = None
    scope: ApprovalScope = "once"
    #: The mode resolved the card, not the owner (task 830).
    never_ask: bool = False


def _wake_expired(pending: _Pending, ending: dict[str, int]) -> None:
    if pending.run_id not in ending and not pending.waiter.done():
        pending.waiter.set_result("expired")


class ApprovalBroker:
    #: Set when pushes are on; a missing notifier is the normal test setup.
    notify: "PushNotifier | None" = None

    def __init__(self, store: ApprovalStore, timeout: float) -> None:
        self.store = store
        self._timeout = timeout
        self._pending: dict[str, _Pending] = {}
        #: The deciding request's id by approval id, from the moment a
        #: decision is made until the waiting gate reads its answer.
        self._decision_requests: dict[str, str] = {}
        #: The answer a cancelled wait left behind, by run id, for the
        #: gate check that was cancelled to write its line from.
        self._cancelled_answers: dict[str, ApprovalAnswer] = {}
        #: Live run grants (task 392) by run id; memory only.
        self._run_grants: dict[str, int] = {}
        self._decision_scopes: dict[str, ApprovalScope] = {}
        #: Cards Never ask resolved, until the waiting gate reads it.
        self._never_ask: set[str] = set()
        self._ending: dict[str, int] = {}
        self._expired_at_end: set[str] = set()

    @property
    def timeout_seconds(self) -> float:
        """How long one approval waits before it expires; pushes expire with it."""
        return self._timeout

    async def request(self, request: ApprovalRequest) -> ApprovalAnswer:
        """The card's answer, or why no card opened (task 424)."""
        if request.run_id in self._ending:
            return ApprovalAnswer(None, "not_running")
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
        pending = _Pending(
            request.run_id, float("inf"), loop.create_future(), loop, loop.create_future()
        )
        self._pending[approval_id] = pending
        try:
            approval, refusal = await self._open(approval_id, request)
            if approval is None:
                return ApprovalAnswer(None, refusal if refusal is not None else "not_running")
            if not pending.waiter.done():
                settled = await self._settled_answer(approval_id, request.run_id, pending)
                if settled is not None:
                    return settled
            pending = replace(pending, deadline=loop.time() + self._timeout)
            self._pending[approval_id] = pending
            try:
                async with asyncio.timeout_at(pending.deadline):
                    if (
                        self.notify is not None
                        and not pending.waiter.done()
                        and request.run_id not in self._ending
                    ):
                        # Tell the phone once, inside the deadline and
                        # the cleanup below: a failed push never leaves
                        # a pending card nobody is waiting on. A waiter
                        # already resolved during the open needs no push.
                        await self.notify.approval_needed(approval)
                    pending = replace(pending, listening=True)
                    self._pending[approval_id] = pending
                    resolution = await pending.waiter
            except TimeoutError:
                await asyncio.to_thread(self.store.expire, approval_id)
                return ApprovalAnswer(
                    "expired",
                    scope=self._decision_scopes.pop(approval_id, "once"),
                    request_id=self._decision_requests.pop(approval_id, None),
                    never_ask=approval_id in self._never_ask,
                )
            except asyncio.CancelledError:
                # The waiter may already hold the owner's answer: a
                # cancel that lands after the decision but before this
                # wait resumes must report that answer, not rewrite it
                # as expired. The store row already says allowed or
                # denied (expiring only touches a pending row); the
                # gate's line must agree with it (task 478).
                if approval_id not in self._expired_at_end:
                    await self._expire_after_cancel(approval_id)
                self._record_cancelled(request.run_id, approval_id, pending)
                raise
            except Exception:
                await asyncio.to_thread(self.store.expire, approval_id)
                raise
            return ApprovalAnswer(
                resolution,
                scope=self._decision_scopes.pop(approval_id, "once"),
                request_id=self._decision_requests.pop(approval_id, None),
                never_ask=approval_id in self._never_ask,
            )
        finally:
            self._pending.pop(approval_id, None)
            self._never_ask.discard(approval_id)
            self._expired_at_end.discard(approval_id)
            pending.finished.set_result(None)

    async def _settled_answer(
        self, approval_id: str, run_id: str, pending: _Pending
    ) -> ApprovalAnswer | None:
        """The answer if the row settled while it opened, else ``None``.

        A run ending writes its terminal row and expires the card in
        that transaction, before ``end_run`` runs, without waking the
        waiter: answer with that resolution instead of waiting out
        the timeout (task 424). The read runs in a thread, like the
        open (task 397).
        """
        try:
            settled = await asyncio.to_thread(self.store.status_of, approval_id)
        except asyncio.CancelledError:
            await self._expire_after_cancel(approval_id)
            self._record_cancelled(run_id, approval_id, pending)
            raise
        if settled == "pending":
            return None
        return ApprovalAnswer(
            settled if settled is not None else "expired",
            request_id=self._decision_requests.pop(approval_id, None),
            scope=self._decision_scopes.pop(approval_id, "once"),
            never_ask=approval_id in self._never_ask
            or await asyncio.to_thread(self.store.decided_kind_of, approval_id) == "never_ask",
        )

    def _record_cancelled(self, run_id: str, approval_id: str, pending: _Pending) -> None:
        """Leave the cancelled wait's answer for the gate's line (task 478)."""
        answered = (
            pending.waiter.result()
            if pending.waiter.done() and not pending.waiter.cancelled()
            else None
        )
        self._cancelled_answers[run_id] = ApprovalAnswer(
            answered if answered is not None else "expired",
            request_id=self._decision_requests.pop(approval_id, None),
            scope=self._decision_scopes.pop(approval_id, "once"),
            never_ask=approval_id in self._never_ask,
        )

    def note_cancelled_answer(self, run_id: str, answer: ApprovalAnswer) -> None:
        """Leave an answer a check was cancelled after receiving (task 478).

        The broker's wait already returned, so nothing here records
        the cancellation; the gate hands the answer back so its line
        still says what the owner decided.
        """
        self._cancelled_answers[run_id] = answer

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
                    pending = self._pending.get(approval_id)
                    if pending is not None:
                        self._record_cancelled(request.run_id, approval.id, pending)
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

    def take_cancelled_answer(self, run_id: str) -> ApprovalAnswer | None:
        """The answer a cancelled wait on ``run_id`` left, once."""
        return self._cancelled_answers.pop(run_id, None)

    def grant_run(self, run_id: str, revision: int) -> None:
        self._run_grants[run_id] = revision

    def has_run_grant(self, run_id: str, revision: int) -> bool:
        return self._run_grants.get(run_id) == revision

    def decide(
        self,
        approval_id: str,
        allow: bool,
        device_id: int,
        proof: DeviceProof | None,
        request_id: str | None = None,
        always_allow_site: bool = False,
        scope: ApprovalScope = "once",
    ) -> Approval | None:
        if scope == "run" and not allow:
            raise ScopeNotOfferedError("a run grant is an allow, never a deny")
        pending = self._pending.get(approval_id)
        if pending is None or pending.waiter.done() or pending.run_id in self._ending:
            return None
        if asyncio.get_running_loop().time() >= pending.deadline:
            self.store.expire(approval_id)
            pending.waiter.set_result("expired")
            return None
        decision = self.store.decide(approval_id, allow, device_id, proof, always_allow_site, scope)
        if decision is not None:
            self._decision_scopes[approval_id] = scope
            # Record the deciding request only now that a decision
            # exists, keyed by the approval it decided: a decide that
            # returns None above leaves nothing for a later line to pick up.
            if request_id is not None:
                self._decision_requests[approval_id] = request_id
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
                pending.loop.call_soon_threadsafe(_wake_expired, pending, self._ending)

    def resolve_never_ask(self) -> None:
        """Resolve pending cards as Never ask allows (task 830).

        May run on a worker thread; waiters wake on their own loop.
        """
        allowed, expired = self.store.resolve_pending_never_ask()
        for approval_id in allowed:
            self._never_ask.add(approval_id)
            pending = self._pending.get(approval_id)
            if pending is not None and not pending.waiter.done():
                pending.loop.call_soon_threadsafe(
                    lambda p=pending: not p.waiter.done() and p.waiter.set_result("allowed")
                )
        for approval_id in expired:
            pending = self._pending.get(approval_id)
            if pending is not None and not pending.waiter.done():
                pending.loop.call_soon_threadsafe(_wake_expired, pending, self._ending)

    async def end_run(
        self,
        run_id: str,
        *,
        drain: Callable[[], Awaitable[None]] | None = None,
        after_expiry: Callable[[], None] | None = None,
    ) -> None:
        """Fence decisions before yielding, then drain writes and expire cards."""
        self._ending[run_id] = self._ending.get(run_id, 0) + 1
        self._run_grants.pop(run_id, None)

        async def settle() -> None:
            expired: set[str] = set()
            try:
                if drain is not None:
                    await drain()
                waiting = {
                    key for key, p in self._pending.items() if p.run_id == run_id and p.listening
                }
                await asyncio.to_thread(self.store.expire_run, run_id)
                expired = waiting
            finally:
                wait = self._end_waiters(run_id, expired)
            try:
                if after_expiry is not None:
                    after_expiry()
            finally:
                if wait:
                    await asyncio.gather(*wait)

        def failed(error: BaseException) -> None:
            logger.warning(
                "approval_cleanup_failed", extra={"run_id": run_id, "error": type(error).__name__}
            )

        try:
            await finish_teardown(settle(), on_failure=failed)
        finally:
            self._ending[run_id] -= 1
            if self._ending[run_id] == 0:
                del self._ending[run_id]

    def _end_waiters(self, run_id: str, expired: set[str]) -> list[asyncio.Future[None]]:
        ready: list[asyncio.Future[None]] = []
        loop = asyncio.get_running_loop()
        for approval_id, pending in tuple(self._pending.items()):
            if pending.run_id != run_id:
                continue
            self._decision_requests.pop(approval_id, None)
            self._decision_scopes.pop(approval_id, None)
            if pending.loop is not loop:
                pending.loop.call_soon_threadsafe(pending.waiter.cancel)
                continue
            if pending.listening and approval_id in expired:
                # This expired card is waiting, not opening or notifying.
                # Its gate writes the step inline as request() unwinds.
                self._expired_at_end.add(approval_id)
                ready.append(pending.finished)
            pending.waiter.cancel()
        return ready
