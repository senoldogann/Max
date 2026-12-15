"""The vault tools as the daemon serves them: guarded like the other input tools."""

from pathlib import Path

from maxd.agent.tools.browser_login import BrowserLoginTools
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
    read. A made login (``browser_create_login``, task 634) is the same: it
    always asks, and writes the vault before it touches the page. The helper
    path comes from MAX_VAULT_HELPER_PATH at call time; a missing path makes
    the vault unavailable, with no fallback.
    """
    store = VaultStore(database_path, VaultHelper(timeout=VAULT_HELPER_TIMEOUT_SECONDS))
    runs = RunStore(database_path)
    control = OwnerControlGate(gate, browser.owner_control)
    tools = VaultTools(store, browser, runs, control).registry()
    login = BrowserLoginTools(browser, control, store, runs).registry()
    return guard_tools(tools.combined(login), browser.owner_control)
