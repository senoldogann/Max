"""One event-loop broker for pending secret cards, mirroring approvals.

The run waits here exactly as it waits for an approval: the same
timeout, the same stop and stop-all (the run task's cancellation and
``end_run``), the same push. The value crosses only ``save`` into the
vault seam; it is never stored on the broker, the row or an event.
"""

import asyncio
import logging
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING

from maxd.approvals.types import DecidedCredentialKind
from maxd.secret_requests.types import (
    SecretOutcome,
    SecretRequest,
    SecretRequestInput,
)
from maxd.secret_requests.vault_seam import SecretSaveRequest, SecretVaultSeam
from maxd.store.device_proof import DeviceProof
from maxd.store.secret_requests import SecretRequestStore
from maxd.teardown import finish_teardown

if TYPE_CHECKING:
    from maxd.notify.notifier import PushNotifier


logger = logging.getLogger(__name__)


def _save_failed_after_disconnect(request_id: str, error: BaseException) -> None:
    logger.warning(
        "admitted_secret_save_failed",
        extra={"request_id": request_id, "error": type(error).__name__},
    )


@dataclass(frozen=True, slots=True)
class _Pending:
    run_id: str
    deadline: float
    waiter: asyncio.Future[SecretOutcome]


@dataclass(slots=True)
class _AdmittedSave:
    run_id: str
    device_id: int
    credential_kind: DecidedCredentialKind
    teardown: asyncio.Event | None = None


class SecretBroker:
    #: Set when pushes are on; a missing notifier is the normal test setup.
    notify: "PushNotifier | None" = None

    def __init__(self, store: SecretRequestStore, timeout: float, vault: SecretVaultSeam) -> None:
        self.store = store
        self._timeout = timeout
        self._vault = vault
        self._pending: dict[str, _Pending] = {}
        self._ending: dict[str, int] = {}
        self._saving: dict[str, _AdmittedSave] = {}

    @property
    def timeout_seconds(self) -> float:
        """How long one card waits before it expires; pushes expire with it."""
        return self._timeout

    async def request(self, request: SecretRequestInput) -> SecretOutcome | None:
        """Ask and wait. None when the run may not ask now (not running,
        or another card already waits on the owner)."""
        if request.run_id in self._ending:
            return None
        row = self.store.open(request)
        if row is None:
            return None
        loop = asyncio.get_running_loop()
        pending = _Pending(row.run_id, loop.time() + self._timeout, loop.create_future())
        self._pending[row.id] = pending
        if self.notify is not None:
            # Tell the phone once; the push names the site, never a value.
            await self.notify.secret_needed(row)
        try:
            async with asyncio.timeout_at(pending.deadline):
                return await pending.waiter
        except TimeoutError:
            self.store.expire(row.id)
            return SecretOutcome("expired")
        except asyncio.CancelledError:
            self.store.expire(row.id)
            raise
        finally:
            self._pending.pop(row.id, None)

    async def save(
        self,
        request_id: str,
        value: str,
        device_id: int,
        proof: DeviceProof | None,
    ) -> SecretRequest | None:
        """Admit one proved Save before crossing into the vault.

        A vault failure does not settle the card and releases the slot.
        If teardown owns the card by the time the vault succeeds, the
        receipt is for the owner only; the run keeps its expired card.
        """
        pending = self._pending.get(request_id)
        if (
            pending is None
            or pending.waiter.done()
            or pending.run_id in self._ending
            or request_id in self._saving
        ):
            return None
        if asyncio.get_running_loop().time() >= pending.deadline:
            self.store.expire(request_id)
            pending.waiter.set_result(SecretOutcome("expired"))
            return None
        begun = self.store.begin_save(request_id, device_id, proof)
        if begun is None:
            return None
        row, credential_kind = begun
        admitted = self._saving[request_id] = _AdmittedSave(row.run_id, device_id, credential_kind)
        request = SecretSaveRequest(row.id, row.label, row.site, row.kind, value)
        try:
            # A disconnected device cannot interrupt a vault write that
            # might already have stored the value without a receipt.
            return await finish_teardown(
                self._save_admitted(admitted, pending, request),
                on_failure=partial(_save_failed_after_disconnect, request_id),
            )
        finally:
            del self._saving[request_id]

    async def _save_admitted(
        self, admitted: _AdmittedSave, pending: _Pending, request: SecretSaveRequest
    ) -> SecretRequest | None:
        # Proof can pass before the fence while the vault call is not yet running.
        if admitted.run_id in self._ending or pending.waiter.done():
            return None
        entry_ref = await self._vault.save(request)
        if (teardown := admitted.teardown) is not None:
            # Preserve the ref-free expiry event before changing the
            # owner's row. Stop never waits for a vault call.
            await teardown.wait()
            receipt = await asyncio.to_thread(
                self.store.record_expired_save,
                request.request_id,
                admitted.run_id,
                admitted.device_id,
                admitted.credential_kind,
                entry_ref,
            )
            return replace(receipt, entry_ref=None) if receipt is not None else None
        if pending.waiter.cancelled():
            return None
        saved = self.store.complete_save(
            request.request_id, admitted.device_id, admitted.credential_kind, entry_ref
        )
        if saved is not None and not pending.waiter.done():
            pending.waiter.set_result(SecretOutcome("saved", entry_ref))
        return saved

    def cancel(self, request_id: str, device_id: int) -> SecretRequest | None:
        """Cancel one pending card and wake its run with the refusal."""
        pending = self._pending.get(request_id)
        if pending is None or pending.waiter.done() or pending.run_id in self._ending:
            return None
        if asyncio.get_running_loop().time() >= pending.deadline:
            self.store.expire(request_id)
            pending.waiter.set_result(SecretOutcome("expired"))
            return None
        cancelled = self.store.cancel(request_id, device_id)
        if cancelled is not None:
            pending.waiter.set_result(SecretOutcome("cancelled"))
        return cancelled

    @contextmanager
    def ending_run(self, run_id: str) -> Generator[None]:
        """Fence cards while the approval writer drains, without touching the vault."""
        self._ending[run_id] = self._ending.get(run_id, 0) + 1
        if self._ending[run_id] == 1:
            for admitted in self._saving.values():
                if admitted.run_id == run_id:
                    admitted.teardown = asyncio.Event()
        try:
            yield
        finally:
            self._ending[run_id] -= 1
            if self._ending[run_id] == 0:
                # A failed approval write must not reopen any fenced card.
                self._end_waiters(run_id)
                del self._ending[run_id]
                for admitted in self._saving.values():
                    if admitted.run_id == run_id and admitted.teardown is not None:
                        admitted.teardown.set()

    def end_run(self, run_id: str) -> None:
        try:
            self.store.expire_run(run_id)
        finally:
            self._end_waiters(run_id)

    def _end_waiters(self, run_id: str) -> None:
        for pending in tuple(self._pending.values()):
            if pending.run_id == run_id:
                pending.waiter.cancel()
