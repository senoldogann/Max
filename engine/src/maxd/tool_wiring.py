"""The tools a claude-subscription run is served, wired over the daemon's services.

Split from :mod:`maxd.main` (the 400-line limit, review 528 r1 M4); the
entry point re-exports :func:`tool_registry` for the eval harness.
"""

from datetime import UTC, datetime
from pathlib import Path

from maxd.agent.local_time import system_zone
from maxd.agent.tools.ask import AskOwner
from maxd.agent.tools.calendar import CalendarTools
from maxd.agent.tools.flight_search import FlightSearchTools
from maxd.agent.tools.gate import Gate
from maxd.agent.tools.generate_image import GenerateImage
from maxd.agent.tools.goals import GoalTools
from maxd.agent.tools.mail import MailTools
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.messages import MessagesTools
from maxd.agent.tools.owner_control import controlled_tools
from maxd.agent.tools.page_files import PresentPage
from maxd.agent.tools.page_host import BrowserPageHost
from maxd.agent.tools.present import PresentItems
from maxd.agent.tools.recall import RecallTools
from maxd.agent.tools.refusal_recording import recording_refusals
from maxd.agent.tools.registry import ToolRegistry
from maxd.agent.tools.request_secret import RequestSecret
from maxd.agent.tools.shell import ShellTools
from maxd.agent.tools.taint import tainting, untrusted_mark
from maxd.agent.tools.vault_wiring import guarded_vault_registry
from maxd.agent.tools.watch_video import WatchVideoTools
from maxd.agent.tools.web_fetch import WebFetchTools
from maxd.agent.tools.web_search import WebSearchTools
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS
from maxd.browser.replay_trail import ReplayTrail
from maxd.browser.service import BrowserService
from maxd.desktop.service import DesktopService
from maxd.secret_requests.broker import SecretBroker
from maxd.secret_requests.vault_seam import UnavailableSecretVault
from maxd.settings import Settings
from maxd.step_refused import StepRefused
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.goals import GoalStore, ScheduleStore
from maxd.store.mail_drafts import MailDraftStore
from maxd.store.runs import RunStore
from maxd.store.secret_requests import SecretRequestStore


def tool_registry(
    settings: Settings,
    browser: BrowserService,
    desktop: DesktopService,
    gate: Gate,
    memory_tools: MemoryTools,
    replay_trail: ReplayTrail | None = None,
    secret_broker: SecretBroker | None = None,
    shell_tools: ShellTools | None = None,
) -> ToolRegistry:
    """Every tool a claude-subscription run is served, as the model sees them.

    Public so the eval harness renders the same tools the daemon serves.
    The daemon passes its shared secret broker, so the card the tool
    opens is the one the device routes settle; without one (the eval
    harness) the tool still renders, over an unavailable vault seam.
    The daemon passes its shell tools too, so shutdown kills their jobs.

    The whole registry sits inside the refusal-recording wrapper
    (task 387): a step refused before any card records one
    ``step_refused`` run event, in its own transaction, before the
    refusal returns to the model. The sink appends through the run
    store, which writes nothing once the run is terminal.
    """
    secrets = secret_broker or SecretBroker(
        SecretRequestStore(settings.database_path),
        APPROVAL_TIMEOUT_SECONDS,
        UnavailableSecretVault(),
    )
    runs = RunStore(settings.database_path)
    taint = ConversationTaintStore(settings.database_path)

    def record_refusal(run_id: str, event: StepRefused) -> None:
        runs.append_event(run_id, event)

    return recording_refusals(
        controlled_tools(
            browser,
            desktop,
            gate,
            home=Path.home(),
            data_dir=settings.data_dir,
            replay_trail=replay_trail,
        )
        .combined(
            GoalTools(
                GoalStore(settings.database_path),
                gate,
                ScheduleStore(settings.database_path),
                # Only claude-subscription reaches this registry:
                # provider_config in maxd.main sends opencode-go and
                # scripted to their own runners, and _run_claude is
                # the sole tool_registry caller. A schedule created
                # here is pinned to that provider.
                provider="claude-subscription",
                owner_zone=system_zone,
                now=lambda: datetime.now(UTC),
            ).registry()
        )
        .combined(memory_tools.registry())
        .combined(RecallTools(settings.database_path, gate).registry())
        .combined(CalendarTools.on_this_mac(gate).registry())
        .combined(MessagesTools.on_this_mac(gate, BrowserPageHost(browser)).registry())
        .combined(MailTools.on_this_mac(gate, MailDraftStore(settings.database_path)).registry())
        .combined(WebSearchTools.on_this_mac(gate, untrusted_mark(taint)).registry())
        .combined(FlightSearchTools.on_this_mac(gate, untrusted_mark(taint)).registry())
        .combined((shell_tools or shell_tools_on_this_mac(settings, gate)).registry())
        .combined(WebFetchTools.on_this_mac(gate).registry())
        .combined(WatchVideoTools.on_this_mac(gate).registry())
        .combined(GenerateImage.on_this_mac(settings).registry())
        .combined(PresentItems().registry())
        .combined(guarded_vault_registry(settings.database_path, browser, gate))
        .combined(PresentPage(settings.workspace_dir).registry())
        .combined(AskOwner().registry())
        .combined(RequestSecret(secrets).registry())
        .wrapped(tainting(taint)),
        record_refusal,
    )


def shell_tools_on_this_mac(settings: Settings, gate: Gate) -> ShellTools:
    # Taint is task 319; until its real signal lands every run counts as
    # tainted (review-424), so every command asks in every mode, safe
    # ones and Full Auto included, and the sandbox denies the network.
    # Landing 319 replaces this with the conversation's real signal.
    return ShellTools.on_this_mac(
        gate, home=Path.home(), data_dir=settings.data_dir, tainted=lambda run: True
    )
