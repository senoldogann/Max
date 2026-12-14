"""The vault tools as the daemon serves them: guarded like the other input tools."""

from pathlib import Path

from maxd.agent.tools.gate import Gate
from maxd.agent.tools.owner_control import OwnerControlGate, guard_tools
from maxd.agent.tools.registry import ToolRegistry
from maxd.agent.tools.vault import VaultTools
from maxd.browser.service import BrowserService
from maxd.store.runs import RunStore
from maxd.vault.helper import VaultHelper
from maxd.vault.protocol import VAULT_HELPER_TIMEOUT_SECONDS
from maxd.vault.store import VaultStore


def guarded_vault_registry(
    database_path: Path, browser: BrowserService, gate: Gate
) -> ToolRegistry:
    """The vault tools behind owner control and the gate.

    A fill is refused while the owner holds the run's live view, and goes
    through the gate (web_browsing, top-level host) before the secret is
    read. The helper path comes from MAX_VAULT_HELPER_PATH at call time; a
    missing path makes the vault unavailable, with no fallback.
    """
    tools = VaultTools(
        VaultStore(database_path, VaultHelper(timeout=VAULT_HELPER_TIMEOUT_SECONDS)),
        browser,
        RunStore(database_path),
        OwnerControlGate(gate, browser.owner_control),
    )
    return guard_tools(tools.registry(), browser.owner_control)
