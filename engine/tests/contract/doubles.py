"""Test doubles for the permission contract: a fake Mac, no model."""

import shutil
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import RunContext
from maxd.desktop.input import Step
from maxd.desktop.service import PreparedControl, Snapshot
from maxd.desktop.view import AxNode
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent
from maxd.store import DeviceTokenStore
from maxd.store.device_proof import encode_base64url


class Driver:
    """A fake Mac: one button (or text area) whose label tests set."""

    def __init__(self) -> None:
        self.app = "test.editor"
        self.role = "AXButton"
        self.label = "Refresh"
        self.applied: list[str] = []

    def identify(self, app: str | None) -> str:
        return self.app

    def read(self, app: str | None) -> Snapshot:
        return Snapshot(self.app, 2, AxNode(self.role, 42, title=self.label), False)

    def focus(self, app: str) -> None:
        self.applied.append(f"focus:{app}")

    def restore_focus(self) -> str | None:
        return None

    def prepare(self, snapshot: Snapshot, key: int, step: Step) -> PreparedControl:
        return PreparedControl(
            ActionIdentity(self.app, self.role, self.label, ()),
            lambda: self.applied.append(step.action),
        )


class Provider:
    """No model: the probes call tools directly over LocalMcp."""

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncGenerator[StreamEvent]:
        yield Done()


@dataclass(frozen=True, slots=True)
class Credentials:
    """One paired device with an enrolled proof key."""

    token: str
    device_id: int
    private: ec.EllipticCurvePrivateKey


@dataclass(frozen=True, slots=True)
class Handle:
    """A run a probe can call tools as, and its conversation."""

    run: RunContext
    token: str
    conversation_id: str


@dataclass(frozen=True, slots=True)
class Result:
    """One tool call's answer over LocalMcp."""

    text: str
    is_error: bool


def fresh_credentials(database_path: Path, name: str) -> Credentials:
    """Pair a device row directly and enroll a proof key on it."""
    devices = DeviceTokenStore(database_path)
    token = devices.create_device_token(name)
    device_id = devices.device_id(token)
    assert device_id is not None
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    assert devices.set_proof_key(device_id, encode_base64url(der))
    return Credentials(token, device_id, private)


def copy_folder(source: Path, target: Path) -> Path:
    """Copy a data folder as a backup would: main file plus ``-wal``.

    The ``-shm`` index is left behind; SQLite rebuilds it on open.
    """
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("*-shm"))
    return target
