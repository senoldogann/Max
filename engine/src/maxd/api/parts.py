"""The constructed pieces the app factory and the routes share."""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass

from maxd.agent.tools.mcp_server import LocalMcp
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import RunLauncher
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.service import BrowserService
from maxd.browser.teach_service import TeachService
from maxd.desktop.escape_stop import EscapeStop
from maxd.live import BrowserLiveHub
from maxd.live.desktop import DesktopLiveHub
from maxd.live.handoff import OwnerControl
from maxd.memory import MemoryFiles
from maxd.memory.writer import MemoryWriter
from maxd.pairing.sessions import DeviceSessions
from maxd.pairing.state import Pairing
from maxd.run_watchers import RunWatchers
from maxd.schedules.hook_secrets import HookSecretStore
from maxd.schedules.scheduler import SystemClock
from maxd.secret_requests.broker import SecretBroker
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.attachments import AttachmentStore
from maxd.store.goals import GoalStore, ScheduleStore


@dataclass(frozen=True, slots=True)
class EngineParts:
    """Everything the app factory builds before the FastAPI surfaces exist."""

    live_hub: BrowserLiveHub
    desktop: DesktopLiveHub
    files: MemoryFiles
    memory_writer: MemoryWriter
    token_store: DeviceTokenStore
    conversation_store: ConversationStore
    run_store: RunStore
    schedules: ScheduleStore
    hook_secrets: HookSecretStore
    schedules_changed: asyncio.Event
    clock: SystemClock
    pairing: Pairing
    sessions: DeviceSessions
    approval_broker: ApprovalBroker
    secret_broker: SecretBroker
    launcher: RunLauncher
    goals: GoalStore
    ideas: IdeaGeneration
    mcps: tuple[LocalMcp, ...]
    attachments: AttachmentStore
    #: The runs' browser, so the owner-started profile routes can close
    #: its session while they work on the profile itself (task 555).
    browser: BrowserService
    #: Who holds control of each run; shared with the run's tools through the browser service.
    owner_control: OwnerControl
    #: Who holds each run's event stream; the push notifier reads it.
    run_watchers: RunWatchers
    teach: TeachService
    teach_enabled: bool
    escape_stop: EscapeStop
    #: Called with a deleted chat's id, so its shell jobs die with it
    #: (review-424-r3). None when no shell tools are wired (tests).
    chat_deleted: Callable[[str], Awaitable[None]] | None = None
    #: Closes Chrome and forgets every tab; the next browser action launches it
    #: again. The owner erase awaits it before the profile goes (review-386
    #: finding 4). False when Chrome did not close in time (recheck-386-r2, F2).
    #: None when no browser is wired (tests).
    reset_browser: Callable[[], Awaitable[bool]] | None = None
    #: Kills every background shell job before the owner erase starts, so none
    #: is left running while its workspace goes (recheck-386-r3). None when no
    #: shell tools are wired (tests).
    kill_shell_jobs: Callable[[], Awaitable[None]] | None = None
    #: Called on the loop with MEMORY.md's size after an owner save, so
    #: an oversized save schedules the tidy recheck (task 779). None
    #: when no memory maintenance is wired (tests).
    memory_saved: Callable[[int], None] | None = None
    #: The reflection trigger loop, run beside the scheduler in the
    #: lifespan. None when no memory maintenance is wired (tests).
    reflection_loop: Callable[[], Coroutine[object, object, None]] | None = None
