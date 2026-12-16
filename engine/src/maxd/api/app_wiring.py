"""Memory maintenance and run-launcher wiring for the app factory."""

import asyncio
from dataclasses import dataclass

from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.api.go_run import public_go_tools
from maxd.api.run_launch import RUN_LIMITS, RunLauncher, RunToolAccess
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.browser.service import BrowserService
from maxd.desktop.keep_awake import system_keep_awake
from maxd.desktop.screen import require_desktop_ready
from maxd.memory import MemoryFiles
from maxd.memory.reflection_wiring import MemoryReflection
from maxd.memory.review_trigger import MemoryReview, memory_policy, wire_memory_review
from maxd.memory.writer import MemoryWriter
from maxd.providers.base import Provider
from maxd.providers.opencode_go import OpenCodeGo
from maxd.schedules.scheduler import SystemClock
from maxd.secret_requests.broker import SecretBroker
from maxd.secret_requests.vault_seam import UnavailableSecretVault
from maxd.settings import Settings
from maxd.store.approvals import ApprovalStore
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.memory_proposed import MemoryProposedStore
from maxd.store.memory_reflection import MemoryReflectionStore
from maxd.store.memory_review_state import MemoryReviewStateStore
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import latest_tidy_finish
from maxd.store.secret_requests import SecretRequestStore


@dataclass(frozen=True, slots=True)
class MemoryMaintenance:
    """Memory maintenance wiring (task 546).

    ``writer`` is the chat tools' memory writer: committed writes on
    that writer and on the app's owner-save writer trigger keyed
    memory review passes. The old tidy is gone.
    """

    writer: MemoryWriter


def start_memory_maintenance(
    settings: Settings,
    launcher: RunLauncher,
    memory: MemoryMaintenance,
    files: MemoryFiles,
    writer: MemoryWriter,
    provider: Provider | None,
) -> MemoryReflection | None:
    """Start memory maintenance: the keyed review and reflection.

    Both writers' committed writes (chat, reflection, owner saves)
    evaluate, dispatch goes through the launcher's ``memory_review``
    entry so Stop, stop-all, the watchdog and shutdown reach the
    pass, and an over-budget or loose-line file at startup rechecks
    without waiting for a write. Without a provider there is nothing
    to run a pass with.
    """
    if provider is not None:
        review = MemoryReview(
            data_dir=settings.data_dir,
            files=files,
            writer=writer,
            provider=provider,
            state=MemoryReviewStateStore(settings.database_path),
            policy=memory_policy(PolicyStore(settings.database_path)),
            dispatch=lambda work: launcher.memory_review(lambda run: work()),
            refuse=launcher.refuse_when_closing,
            choice=lambda: settings.claude_choice,
            tidy_last_finished=lambda: latest_tidy_finish(settings.database_path),
        )
        try:
            loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        wire_memory_review(writer, review, loop)
        wire_memory_review(memory.writer, review, loop)
        if loop is not None:
            review.changed()
        db = settings.database_path
        return MemoryReflection(
            files, writer, provider, MemoryReflectionStore(db), MemoryProposedStore(db),
            MemoryHistoryStore(db), policy=memory_policy(PolicyStore(db)),
            dispatch=lambda work: launcher.memory_reflection(lambda run: work()),
            refuse=launcher.refuse_when_closing, mode=settings.memory_reflection_mode,
            choice=lambda: settings.claude_choice)  # fmt: skip
    return None


def build_launcher(
    settings: Settings,
    provider: Provider | None,
    mcp: LocalMcp | None,
    broker: ApprovalBroker | None,
    browser: BrowserService,
    clock: SystemClock,
    secret_broker: SecretBroker | None = None,
) -> tuple[ApprovalBroker, SecretBroker, RunLauncher]:
    access = (
        RunToolAccess(
            f"http://127.0.0.1:{settings.port}{MCP_PATH}",
            mcp.tokens,
            scheduled_actions=mcp.scheduled_actions,
            sub_agents=True,
        )
        if mcp
        else None
    )
    approval_broker = broker or ApprovalBroker(
        ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS
    )
    go_tools = (
        public_go_tools(approval_broker, PolicyStore(settings.database_path), browser.owner_control)
        if mcp is None and settings.provider == "opencode-go" and isinstance(provider, OpenCodeGo)
        else None
    )
    # The vault seam stays unavailable until tasks 309/310 wire the
    # signed helper; the card, the wait and the signed save are live.
    secrets = secret_broker or SecretBroker(
        SecretRequestStore(settings.database_path),
        APPROVAL_TIMEOUT_SECONDS,
        UnavailableSecretVault(),
    )
    launcher = RunLauncher(
        settings,
        provider,
        require_desktop_ready,
        access,
        approval_broker,
        RUN_LIMITS,
        clock.now,
        browser,
        system_keep_awake(),
        secrets,
        go_tools=go_tools,
        erase_gate=browser.erase_gate,
        owner_control=browser.owner_control,
    )
    return approval_broker, secrets, launcher
