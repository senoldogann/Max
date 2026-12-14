"""The authenticated app with a fake tool provider whose one action asks first.

Shared by the approval API tests: a real broker, gate, policy store and
device table on an isolated database, a paired "fixture phone" client,
and helpers that enroll a proof key on a device row and sign an approval
decision the way the apps do.
"""

import asyncio
import sqlite3
from collections.abc import AsyncGenerator, AsyncIterator, ValuesView
from contextlib import asynccontextmanager
from pathlib import Path
from typing import NamedTuple, cast

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api.app import create_app_with_approvals
from maxd.api.auth import API_VERSION
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.device_proof import canonical_proof_bytes, encode_base64url
from maxd.store.policy import PolicyStore
from maxd.store.tokens import hash_token
from support.waits import HANG_GUARD_SECONDS


class FakeProvider:
    def __init__(self, gate: ApprovalGate, tokens: RunTokens) -> None:
        self.gate = gate
        self.tokens = tokens
        self.started = asyncio.Event()
        self.results: asyncio.Queue[tuple[ToolResult, ToolResult | None]] = asyncio.Queue()
        self.effects: list[str] = []
        self.registry = ToolRegistry(
            ((ToolSpec("fixture_send", "Fixture action.", {"type": "object"}), self._tool),)
        )

    async def _tool(self, run: RunContext, args: JsonObject) -> ToolResult:
        label = str(args["name"])
        decision = await self.gate.check(
            run, "browser_act", ToolTarget("https://mail.example/", "click", "button", label)
        )
        if reason := decision.refusal("The action was not allowed."):
            return ToolResult(reason, True)
        self.effects.append(label)
        return ToolResult("sent in fixture", False)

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
        result = await self.registry.call(run, "fixture_send", {"name": "Send reply"})
        again = None
        if result.is_error:
            again = await self.registry.call(run, "fixture_send", {"name": "Send message"})
        await self.results.put((result, again))
        yield TextDelta(result.text)
        yield Done()


class ApprovalFixture(NamedTuple):
    client: httpx.AsyncClient
    fake: FakeProvider
    store: ApprovalStore
    run_tasks: ValuesView[asyncio.Task[None]]
    app: FastAPI


@asynccontextmanager
async def approval_fixture(tmp_path: Path, timeout: float) -> AsyncGenerator[ApprovalFixture]:
    """The app, its fake provider, and a client signed in as the fixture phone."""
    settings = Settings(data_dir=tmp_path)
    store = ApprovalStore(settings.database_path)
    broker = ApprovalBroker(store, timeout)
    tokens = RunTokens()
    fake = FakeProvider(ApprovalGate(broker, tokens, PolicyStore(settings.database_path)), tokens)
    mcp = LocalMcp(
        BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
        ),
        fake.registry,
        tokens,
    )
    app = create_app_with_approvals(settings, fake, mcp, broker)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture phone")
    async with (
        app.router.lifespan_context(app),
        asyncio.timeout(HANG_GUARD_SECONDS),
        device_client(app, token) as client,
    ):
        yield ApprovalFixture(
            client,
            fake,
            store,
            cast("ValuesView[asyncio.Task[None]]", app.state.run_tasks),
            app,
        )


def device_client(app: FastAPI, token: str) -> httpx.AsyncClient:
    """A client on the app's ASGI transport, signed in with one device token."""
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
    )


async def start_run(client: httpx.AsyncClient, mode: str) -> tuple[str, str]:
    """A new chat in ``mode`` with one message sent; its path and run id."""
    conversation = await client.post("/v1/conversations", json={})
    conversation.raise_for_status()
    path = "/v1/conversations/" + str(conversation.json()["id"])
    patched = await client.patch(path, json={"approval_mode": mode})
    assert patched.json()["approval_mode"] == mode
    run = await client.post(path + "/messages", json={"text": "test permit"})
    run.raise_for_status()
    return path, str(run.json()["run_id"])


def enroll_proof_key(
    client: httpx.AsyncClient, tmp_path: Path
) -> tuple[ec.EllipticCurvePrivateKey, int]:
    """Write a fresh proof key on the calling device's row; its key and id.

    The test owns the store, so it writes the key straight to the row
    instead of going through pairing.
    """
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    token = str(client.headers["Authorization"]).removeprefix("Bearer ").strip()
    database_path = Settings(data_dir=tmp_path).database_path
    with sqlite3.connect(database_path) as connection, connection:
        row = cast(
            "tuple[int] | None",
            connection.execute(
                "SELECT id FROM devices WHERE token_hash = ?", (hash_token(token),)
            ).fetchone(),
        )
        assert row is not None
        connection.execute(
            "UPDATE devices SET proof_public_key = ? WHERE id = ?",
            (encode_base64url(der), row[0]),
        )
    return private, row[0]


def sign_decision(
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    approval_id: str,
    challenge: dict[str, str],
) -> dict[str, str]:
    """The ``proof`` body allowing one approval under one issued challenge."""
    canonical = canonical_proof_bytes(
        device_id,
        f"approval:{approval_id}",
        "pending",
        "allowed",
        "none",
        "approval_decision",
        challenge["nonce"],
    )
    return {
        "challenge_id": challenge["challenge_id"],
        "signature": encode_base64url(private.sign(canonical, ec.ECDSA(hashes.SHA256()))),
    }


async def decision_proof(
    client: httpx.AsyncClient,
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    approval_id: str,
) -> dict[str, str]:
    """A fresh challenge for the calling device, signed to allow one approval."""
    challenge = await client.post("/v1/policy/challenges")
    challenge.raise_for_status()
    return sign_decision(private, device_id, approval_id, cast("dict[str, str]", challenge.json()))
