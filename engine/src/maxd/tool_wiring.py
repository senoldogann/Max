"""The tools a claude-subscription run is served, wired over the daemon's services.

Split from :mod:`maxd.main` (the 400-line limit, review 528 r1 M4); the
entry point re-exports :func:`tool_registry` for the eval harness. A new tool
group is one line in :data:`TOOL_GROUPS` (task 648), never an edit of the
function that combines them.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import reduce
from pathlib import Path

from maxd.agent.local_time import system_zone
from maxd.agent.tools.apple_script import AppleScriptTools
from maxd.agent.tools.ask import AskOwner
from maxd.agent.tools.calendar import CalendarTools
from maxd.agent.tools.contacts import ContactTools
from maxd.agent.tools.files import FileTools
from maxd.agent.tools.find_help import with_find_help
from maxd.agent.tools.flight_search import FlightSearchTools
from maxd.agent.tools.gate import Gate
from maxd.agent.tools.generate_image import GenerateImage
from maxd.agent.tools.goals import GoalTools
from maxd.agent.tools.history_search import HistorySearchTools
from maxd.agent.tools.mail import MailTools
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.messages import MessagesTools
from maxd.agent.tools.owner_control import OwnerControlGate, controlled_tools
from maxd.agent.tools.owner_help import RequestOwnerHelp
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
from maxd.files.refused import ProtectedPaths
from maxd.live.help import HelpBroker
from maxd.media.pictures import CardPictures
from maxd.secret_requests.broker import SecretBroker
from maxd.secret_requests.vault_seam import UnavailableSecretVault
from maxd.settings import Settings
from maxd.step_refused import StepRefused
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.goals import GoalStore, ScheduleStore
from maxd.store.mail_drafts import MailDraftStore
from maxd.store.message_drafts import MessageDraftStore
from maxd.store.runs import RunStore
from maxd.store.secret_requests import SecretRequestStore


@dataclass(frozen=True, slots=True)
class ToolServices:
    """What a tool group is built over: the daemon's services for one registry."""

    settings: Settings
    browser: BrowserService
    desktop: DesktopService
    gate: Gate
    #: ``gate`` that also refuses input tools while the owner holds the run (task 597).
    held_gate: Gate
    memory_tools: MemoryTools
    replay_trail: ReplayTrail | None
    secrets: SecretBroker
    shell_tools: ShellTools | None
    help_requests: HelpBroker
    taint: ConversationTaintStore
    protected: ProtectedPaths


#: One group of tools, built over the daemon's services.
type ToolGroup = Callable[[ToolServices], ToolRegistry]


def _owner_controlled(services: ToolServices) -> ToolRegistry:
    """The browser, browser file and desktop tools, under the owner's control board."""
    return controlled_tools(
        services.browser,
        services.desktop,
        services.gate,
        home=Path.home(),
        data_dir=services.settings.data_dir,
        replay_trail=services.replay_trail,
    )


def _goals(services: ToolServices) -> ToolRegistry:
    database_path = services.settings.database_path
    return GoalTools(
        GoalStore(database_path),
        services.held_gate,
        ScheduleStore(database_path),
        # Only claude-subscription reaches this registry:
        # provider_config in maxd.main sends opencode-go and
        # scripted to their own runners, and _run_claude is
        # the sole tool_registry caller. A schedule created
        # here is pinned to that provider.
        provider="claude-subscription",
        owner_zone=system_zone,
        now=lambda: datetime.now(UTC),
    ).registry()


def _shell(services: ToolServices) -> ToolRegistry:
    shell = services.shell_tools or shell_tools_on_this_mac(services.settings, services.held_gate)
    return shell.registry()


#: Every tool group a claude-subscription run is served (task 648). The order
#: is the order the model sees the tools in, so it is kept as it was served: a
#: new group is one line here, beside the tools it belongs with, and its
#: wiring lives in the tool's own module (an ``on_this_mac`` or ``registry``).
TOOL_GROUPS: tuple[ToolGroup, ...] = (
    _owner_controlled,
    _goals,
    lambda s: s.memory_tools.registry(),
    lambda s: RecallTools(s.settings.database_path, s.held_gate).registry(),
    lambda s: HistorySearchTools(s.settings.database_path, s.held_gate).registry(),
    # A calendar write asks in every mode once the conversation has read
    # untrusted text (review-429), like a shell command.
    lambda s: CalendarTools.on_this_mac(
        s.held_gate, tainted=lambda run: run.taint.is_set()
    ).registry(),
    lambda s: ContactTools.on_this_mac(s.held_gate).registry(),
    lambda s: MessagesTools.on_this_mac(
        s.held_gate, BrowserPageHost(s.browser), MessageDraftStore(s.settings.database_path)
    ).registry(),
    lambda s: MailTools.on_this_mac(
        s.held_gate, MailDraftStore(s.settings.database_path)
    ).registry(),
    lambda s: WebSearchTools.on_this_mac(s.held_gate, untrusted_mark(s.taint)).registry(),
    lambda s: FlightSearchTools.on_this_mac(s.held_gate, untrusted_mark(s.taint)).registry(),
    _shell,
    lambda s: AppleScriptTools.on_this_mac(s.held_gate, untrusted_mark(s.taint)).registry(),
    lambda s: WebFetchTools.on_this_mac(s.held_gate).registry(),
    lambda s: FileTools.on_this_mac(
        s.held_gate, Path.home(), s.settings.data_dir, s.settings.database_path, s.protected
    ).registry(),
    lambda s: WatchVideoTools.on_this_mac(s.held_gate).registry(),
    lambda s: GenerateImage.on_this_mac(s.settings).registry(),
    lambda s: PresentItems(CardPictures.on_this_mac(s.settings), s.held_gate).registry(),
    lambda s: guarded_vault_registry(s.settings.database_path, s.browser, s.gate),
    lambda s: PresentPage(s.settings.workspace_dir).registry(),
    lambda s: AskOwner().registry(),
    lambda s: RequestSecret(s.secrets).registry(),
    lambda s: RequestOwnerHelp(s.help_requests).registry(),
)


def served_tools(services: ToolServices, groups: Sequence[ToolGroup] = TOOL_GROUPS) -> ToolRegistry:
    """The groups built in order and combined into one registry."""
    first, *rest = (group(services) for group in groups)
    return reduce(lambda served, group: served.combined(group), rest, first)


def tool_registry(
    settings: Settings,
    browser: BrowserService,
    desktop: DesktopService,
    gate: Gate,
    memory_tools: MemoryTools,
    replay_trail: ReplayTrail | None = None,
    secret_broker: SecretBroker | None = None,
    shell_tools: ShellTools | None = None,
    protected: ProtectedPaths | None = None,
    help_broker: HelpBroker | None = None,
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
    # The daemon passes its shared help broker, so the push notifier
    # attaches to the same one the tool waits on (task 249).
    help_requests = help_broker or HelpBroker(browser.owner_control, runs.append_event)

    def record_refusal(run_id: str, event: StepRefused) -> None:
        runs.append_event(run_id, event)

    # Every gate except the controlled and vault registries' (which wrap
    # their own) re-checks owner control after an approval (task 597): a
    # shell or memory card approved while the owner holds the run must
    # not execute under their hands.
    taint = ConversationTaintStore(settings.database_path)
    services = ToolServices(
        settings,
        browser,
        desktop,
        gate,
        OwnerControlGate(gate, browser.owner_control),
        memory_tools,
        replay_trail,
        secrets,
        shell_tools,
        help_requests,
        taint,
        # Without the daemon's startup paths (the eval harness, tests) the
        # engine's own code is still refused; main passes the full set.
        protected or ProtectedPaths(None, None, (), Path(__file__).resolve().parent, None),
    )
    tools = served_tools(services).wrapped(tainting(taint))
    return recording_refusals(with_find_help(tools), record_refusal)


def shell_tools_on_this_mac(settings: Settings, gate: Gate) -> ShellTools:
    # The registry marks shell tools as untrusted before dispatch, so the
    # gate and the sandbox read the same persisted conversation latch.
    return ShellTools.on_this_mac(gate, home=Path.home(), data_dir=settings.data_dir)
