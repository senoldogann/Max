"""The authenticated app with a fake provider that asks for one secret.

Shared by the secret-card tests: a real secret broker over a fake
vault seam (the seam records what it was handed, so a test can prove
the value reached the vault and nothing else), a paired fixture phone
client, and the proof-signing helper the apps mirror.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import NamedTuple, cast

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.request_secret import RequestSecret
from maxd.api.app import create_app_with_approvals
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.secret_requests.broker import SecretBroker
from maxd.secret_requests.vault_seam import SecretSaveRequest, SecretVaultUnavailable
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.device_proof import canonical_proof_bytes, encode_base64url
from maxd.store.secret_requests import SecretRequestStore
from support.approval_fixture import device_client
from support.waits import HANG_GUARD_SECONDS

#: The entry ref the fake seam hands back for every save.
ENTRY_REF = "vault_fixture_entry"


class FakeVault:
    """The vault seam as tasks 309/310 will fill it, recording its saves."""

    def __init__(self, unavailable: bool = False) -> None:
        self.unavailable = unavailable
        self.saves: list[SecretSaveRequest] = []

    async def save(self, request: SecretSaveRequest) -> str:
        if self.unavailable:
            raise SecretVaultUnavailable("fixture vault is down")
        self.saves.append(request)
        return ENTRY_REF


class SecretProvider:
    """A provider whose one tool call asks the owner for a secret."""

    def __init__(self, broker: SecretBroker, tokens: RunTokens) -> None:
        self.tokens = tokens
        self.registry = RequestSecret(broker).registry()
        self.started = asyncio.Event()
        self.results: asyncio.Queue[str] = asyncio.Queue()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        assert mcp is not None
        run = self.tokens.resolve(mcp.token)
        assert run is not None
        self.started.set()
        result = await self.registry.call(
            run,
            "request_secret",
            {
                "label": "Example password",
                "reason": "To sign in to Example for you",
                "site": "example.com",
                "kind": "password",
            },
        )
        await self.results.put(result.text)
        yield TextDelta(result.text)
        yield Done()


class SecretFixture(NamedTuple):
    client: httpx.AsyncClient
    fake: SecretProvider
    vault: FakeVault
    store: SecretRequestStore
    run_tasks: set[asyncio.Task[None]]
    app: FastAPI


@asynccontextmanager
async def secret_fixture(
    tmp_path: Path,
    timeout: float = 30.0,
    vault_unavailable: bool = False,
    *,
    seam: FakeVault | None = None,
) -> AsyncGenerator[SecretFixture]:
    """The app, its fake provider and seam, and a fixture-phone client."""
    settings = Settings(data_dir=tmp_path)
    vault = FakeVault(vault_unavailable) if seam is None else seam
    store = SecretRequestStore(settings.database_path)
    broker = SecretBroker(store, timeout, vault)
    approvals = ApprovalBroker(ApprovalStore(settings.database_path), timeout)
    tokens = RunTokens()
    fake = SecretProvider(broker, tokens)
    mcp = LocalMcp(
        BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
        ),
        fake.registry,
        tokens,
    )
    app = create_app_with_approvals(settings, fake, mcp, approvals, broker)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture phone")
    async with (
        app.router.lifespan_context(app),
        asyncio.timeout(HANG_GUARD_SECONDS),
        device_client(app, token) as client,
    ):
        yield SecretFixture(
            client, fake, vault, store, cast("set[asyncio.Task[None]]", app.state.run_tasks), app
        )


async def pending_secret(client: httpx.AsyncClient) -> dict[str, object]:
    """The one pending secret card, once the run has asked."""
    while True:
        listed = await client.get("/v1/secret-requests")
        listed.raise_for_status()
        rows = cast("list[dict[str, object]]", listed.json())
        if rows:
            assert len(rows) == 1
            return rows[0]
        await asyncio.sleep(0.01)


async def save_proof(
    client: httpx.AsyncClient,
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    request_id: str,
) -> dict[str, str]:
    """A fresh challenge for the calling device, signed to save one card."""
    challenge = await client.post("/v1/policy/challenges")
    challenge.raise_for_status()
    payload = cast("dict[str, str]", challenge.json())
    canonical = canonical_proof_bytes(
        device_id,
        f"secret_request:{request_id}",
        "pending",
        "saved",
        "none",
        "secret_save",
        payload["nonce"],
    )
    return {
        "challenge_id": payload["challenge_id"],
        "signature": encode_base64url(private.sign(canonical, ec.ECDSA(hashes.SHA256()))),
    }
