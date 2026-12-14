"""Unit tests: the two approvals and the order of the extension tools (task 560).

The install card comes first and a refusal there sends no CDP command. The
persistence card is asked after Chrome loaded the extension, and its refusal
must leave no record: the extension is gone at the next start. A folder that is
not an extension is refused before the gate, so the owner is not asked about
something that cannot load.
"""

import asyncio
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser_extensions import (
    LIST_TOOL,
    LOAD_TOOL,
    REMOVE_TOOL,
    BrowserExtensionTools,
)
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.browser.driver.extension_rules import ExtensionRefusedError, LoadedExtension
from maxd.browser.driver.types import BrowserDriverError

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
_ID = "a" * 32
_LOADED = LoadedExtension(_ID, "Demo", "1.0", "/src/demo", "/profile/max-extensions/demo")


class _Gate:
    """Records each check and refuses the actions the test names."""

    def __init__(self, *, refused: tuple[str, ...] = ()) -> None:
        self.checks: list[tuple[str, str]] = []
        self._refused = set(refused)

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.checks.append((tool, target.action))
        # An empty reason, so a refusal reads as the tool's own fallback text.
        return GateDecision(target.action not in self._refused)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


class _Loader:
    """A loader double that notes what the tools asked of it."""

    def __init__(self, *, fail: Exception | None = None) -> None:
        self.loads: list[Path] = []
        self.remembered: list[LoadedExtension] = []
        self.removed: list[str] = []
        self.stored: tuple[LoadedExtension, ...] = ()
        self._fail = fail

    async def load(self, source: Path) -> LoadedExtension:
        self.loads.append(source)
        if self._fail is not None:
            raise self._fail
        return _LOADED

    async def remember(self, loaded: LoadedExtension) -> None:
        self.remembered.append(loaded)
        self.stored = (loaded,)

    async def records(self) -> tuple[LoadedExtension, ...]:
        return self.stored

    async def remove(self, extension_id: str) -> LoadedExtension:
        self.removed.append(extension_id)
        if not self.stored:
            raise ExtensionRefusedError("No extension is loaded by Max.")
        return self.stored[0]


def _mounted(gate: _Gate, loader: _Loader) -> BrowserExtensionTools:
    return BrowserExtensionTools(loader, gate)  # type: ignore[arg-type]


def _extension(tmp_path: Path) -> Path:
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "manifest.json").write_text('{"manifest_version": 3, "name": "Demo"}')
    return folder


def test_a_denied_install_loads_nothing(tmp_path: Path) -> None:
    async def run() -> None:
        gate = _Gate(refused=("install",))
        loader = _Loader()
        result = await _mounted(gate, loader).load(_RUN, {"path": str(_extension(tmp_path))})
        assert result.is_error
        assert gate.checks == [(LOAD_TOOL, "install")]
        assert loader.loads == []
        assert loader.remembered == []

    asyncio.run(run())


def test_install_then_persistence_and_the_record(tmp_path: Path) -> None:
    async def run() -> None:
        gate = _Gate()
        loader = _Loader()
        result = await _mounted(gate, loader).load(_RUN, {"path": str(_extension(tmp_path))})
        assert not result.is_error
        assert gate.checks == [(LOAD_TOOL, "install"), (LOAD_TOOL, "persistence")]
        assert len(loader.loads) == 1
        assert loader.remembered == [_LOADED]
        assert "each time its browser starts" in result.text
        assert _ID in result.text

    asyncio.run(run())


def test_without_persistence_the_extension_is_for_this_run_only(tmp_path: Path) -> None:
    async def run() -> None:
        gate = _Gate(refused=("persistence",))
        loader = _Loader()
        result = await _mounted(gate, loader).load(_RUN, {"path": str(_extension(tmp_path))})
        assert not result.is_error
        assert gate.checks == [(LOAD_TOOL, "install"), (LOAD_TOOL, "persistence")]
        assert loader.loads != []
        assert loader.remembered == []
        assert "this run only" in result.text

    asyncio.run(run())


def test_a_folder_without_a_manifest_is_refused_before_the_gate(tmp_path: Path) -> None:
    async def run() -> None:
        gate = _Gate()
        loader = _Loader()
        folder = tmp_path / "checkout"
        folder.mkdir()
        result = await _mounted(gate, loader).load(_RUN, {"path": str(folder)})
        assert result.is_error
        assert "manifest.json" in result.text
        assert gate.checks == []
        assert loader.loads == []

    asyncio.run(run())


def test_a_chrome_failure_is_a_tool_error_without_the_persistence_card(
    tmp_path: Path,
) -> None:
    async def run() -> None:
        gate = _Gate()
        loader = _Loader(fail=BrowserDriverError("Chrome did not answer"))
        result = await _mounted(gate, loader).load(_RUN, {"path": str(_extension(tmp_path))})
        assert result.is_error
        assert "Chrome did not load the extension" in result.text
        assert gate.checks == [(LOAD_TOOL, "install")]

    asyncio.run(run())


def test_a_missing_path_is_refused(tmp_path: Path) -> None:
    async def run() -> None:
        result = await _mounted(_Gate(), _Loader()).load(_RUN, {})
        assert result.is_error
        assert "takes the path" in result.text

    asyncio.run(run())


def test_the_list_is_a_read_and_shows_the_id(tmp_path: Path) -> None:
    async def run() -> None:
        gate = _Gate()
        loader = _Loader()
        loader.stored = (_LOADED,)
        result = await _mounted(gate, loader).listed(_RUN, {})
        assert not result.is_error
        assert gate.checks == [(LIST_TOOL, "look")]
        assert _ID in result.text
        assert "Demo 1.0" in result.text

    asyncio.run(run())


def test_an_empty_list_says_so() -> None:
    async def run() -> None:
        result = await _mounted(_Gate(), _Loader()).listed(_RUN, {})
        assert result.text == "No extension is loaded into Max's browser."

    asyncio.run(run())


def test_remove_asks_and_calls_the_loader(tmp_path: Path) -> None:
    async def run() -> None:
        gate = _Gate()
        loader = _Loader()
        loader.stored = (_LOADED,)
        result = await _mounted(gate, loader).remove(_RUN, {"extension_id": _ID})
        assert not result.is_error
        assert gate.checks == [(REMOVE_TOOL, "remove")]
        assert loader.removed == [_ID]
        assert "next start" in result.text

    asyncio.run(run())


def test_remove_refuses_a_denied_call_and_an_unknown_id() -> None:
    async def run() -> None:
        denied = await _mounted(_Gate(refused=("remove",)), _Loader()).remove(
            _RUN, {"extension_id": _ID}
        )
        assert denied.is_error
        assert "did not allow removing" in denied.text
        unknown = await _mounted(_Gate(), _Loader()).remove(_RUN, {"extension_id": _ID})
        assert unknown.is_error
        assert "No extension is loaded" in unknown.text

    asyncio.run(run())


def test_both_extension_cards_always_ask() -> None:
    """A grant that lasts is asked in every mode, Full Auto included, as a
    SOUL.md write and a file the run did not download are (task 560)."""
    from maxd.agent.tools.approval_gate import _always_asks  # pyright: ignore[reportPrivateUsage]

    folder = "/tmp/demo"
    for action in ("install", "persistence"):
        assert _always_asks(LOAD_TOOL, ToolTarget(folder, action, role="extension"))
    assert not _always_asks(LOAD_TOOL, ToolTarget(folder, "look", role="extension"))
    assert not _always_asks(LIST_TOOL, ToolTarget(folder, "look"))
    assert not _always_asks(REMOVE_TOOL, ToolTarget(_ID, "remove", role="extension"))


def test_remove_refuses_an_id_chrome_could_not_have() -> None:
    async def run() -> None:
        result = await _mounted(_Gate(), _Loader()).remove(_RUN, {"extension_id": "not-an-id"})
        assert result.is_error
        assert "browser_extension_list" in result.text

    asyncio.run(run())
