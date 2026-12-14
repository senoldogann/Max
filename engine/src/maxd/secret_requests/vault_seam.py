"""The signed-save seam between a secret card and the vault.

The value the owner types crosses exactly one boundary inside maxd:
this seam. The broker hands it to ``save`` together with the card's
metadata and gets back the opaque vault entry ref the model may hold.
Nothing else in the engine receives, stores or logs the value.

The real store call behind this seam is tasks 309/310 (the signed
vault helper and its entry store, docs/vault.md): until they land,
``UnavailableSecretVault`` is what production wires, the card's save
answers ``vault_unavailable`` and the request stays pending for a
cancel or the timeout. Wiring the helper means implementing
``SecretVaultSeam`` over it and passing that instance where
``UnavailableSecretVault`` is constructed today; no other code here
changes.
"""

from dataclasses import dataclass, field
from typing import Protocol

from maxd.secret_requests.types import SecretKind


class SecretVaultUnavailable(RuntimeError):
    """The vault cannot take the value right now; nothing was stored."""


@dataclass(frozen=True, slots=True)
class SecretSaveRequest:
    """One save crossing the seam. ``value`` is excluded from the repr
    so a stray log of the request can never carry it."""

    request_id: str
    label: str
    site: str
    kind: SecretKind
    value: str = field(repr=False)


class SecretVaultSeam(Protocol):
    """Where a saved secret goes. Returns the vault entry ref."""

    async def save(self, request: SecretSaveRequest) -> str:
        """Store the value and return its opaque entry ref.

        Raises ``SecretVaultUnavailable`` when the vault cannot take
        it; the request then stays pending and nothing was stored.
        """
        ...


class UnavailableSecretVault:
    """The seam until tasks 309/310 wire the signed vault helper."""

    async def save(self, request: SecretSaveRequest) -> str:
        raise SecretVaultUnavailable("the vault helper is not wired yet")
