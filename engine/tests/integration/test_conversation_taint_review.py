"""The task 319 review fixes, end to end.

Found by an independent red-team review of PR #312: the classification
was a denylist, recall could carry taint across chats unmarked, goal and
schedule writes asked nobody, and several failure paths skipped the
mark or the run's own outcome. Each test here fails if its fix is
removed.
"""

import asyncio
import sqlite3
from pathlib import Path
from time import monotonic

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.taint import CONDITIONAL_TAINT, TOOL_TRUST, asks_when_tainted
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.agent.tools.taint import WITHHELD, tainting, untrusted_mark
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopService
from maxd.main import tool_registry
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.schedules.models import ApprovalMode
from maxd.settings import Settings
from maxd.store import ConversationStore
from maxd.store.approvals import ApprovalStore
from maxd.store.conversation_taint import ConversationTaintStore, RunMissingError
from maxd.store.policy import Choice, PolicyStore
from maxd.store.run_queue import MessageRun, enqueue
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS


def _chat_run(settings: Settings, tainted: bool) -> tuple[str, RunContext]:
    chat = ConversationStore(settings.database_path).create_conversation("review")
    record = enqueue(
        settings.database_path,
        MessageRun(chat.id, "go", "claude-subscription", "full_auto", None),
    )
    assert record is not None
    if tainted:
        ConversationTaintStore(settings.database_path).mark_run(record.id)
    return chat.id, RunContext(
        record.id, "full_auto", None, record.conversation_id, ConversationTaint(tainted)
    )


def test_every_registered_tool_is_classified(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
    desktop = DesktopService(MacDriver(tmp_path), monotonic)
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
    gate = ApprovalGate(broker, RunTokens(), PolicyStore(settings.database_path))
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    memory = MemoryTools(files, gate, tmp_path / "memory-backups", settings.database_path)
    registry = tool_registry(settings, browser, desktop, gate, memory)
    names = [spec.name for spec in registry.specs]
    # 31 at the #312 merge base, plus vault_list, fill_secret and
    # present_page from main. Task 631 adds the two clipboard tools.
    assert {"desktop_clipboard_read", "desktop_clipboard_write"}.issubset(names)
    assert TOOL_TRUST["desktop_clipboard_read"] == "untrusted"
    assert TOOL_TRUST["desktop_clipboard_write"] == "trusted"
    assert asks_when_tainted("desktop_clipboard_write", True)
    unclassified = [name for name in names if name not in TOOL_TRUST]
    assert unclassified == [], f"classify these in TOOL_TRUST: {unclassified}"
    # Conditional cannot park a tool: each one names its rule and the
    # test that pins it, and that test exists.
    conditional = {name for name in names if TOOL_TRUST[name] == "conditional"}
    assert conditional == set(CONDITIONAL_TAINT)
    tests_root = Path(__file__).parents[1]
    sources = "\n".join(path.read_text(encoding="utf-8") for path in tests_root.rglob("test_*.py"))
    for name, (rule, test_name) in CONDITIONAL_TAINT.items():
        assert rule, name
        assert f"def {test_name}(" in sources, f"{name}: missing {test_name}"


@pytest.mark.parametrize(
    ("tool", "taints"),
    [
        ("browser_look", True),
        ("web_search", True),
        ("watch_video", True),
        ("desktop_clipboard_read", True),
        ("desktop_clipboard_write", False),
    ],
)
def test_source_taint_through_the_real_registry(tmp_path: Path, tool: str, taints: bool) -> None:
    """Removing the ``.wrapped(tainting(...))`` line in main.py fails this.

    ``web_search``, ``watch_video`` and ``generate_image`` were found
    unclassified in the merge of main's #525 and #526 into PR #312 (the
    classification test above fails without them); Max's own search and a
    video's captions are outside text, like a page, and mark the same way.
    The clipboard tools are task 631: a read taints, a write does not.
    """

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
        desktop = DesktopService(MacDriver(tmp_path), monotonic)
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
        tokens = RunTokens()
        gate = ApprovalGate(broker, tokens, PolicyStore(settings.database_path))
        files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        files.ensure_seeded()
        memory = MemoryTools(files, gate, tmp_path / "memory-backups", settings.database_path)
        registry = tool_registry(settings, browser, desktop, gate, memory)
        chat_id, run = _chat_run(settings, False)
        _ = tokens.mint(run)
        # An invalid call still goes through the real handler and comes
        # back an error; a source is marked before its handler runs.
        result = await registry.call(run, tool, {"bogus": 1})
        assert result.is_error
        assert run.taint.is_set() is taints
        assert ConversationTaintStore(settings.database_path).is_tainted(chat_id) is taints
        await desktop.close()

    asyncio.run(scenario())


def test_the_daemons_search_hook_marks_and_fails_closed(tmp_path: Path) -> None:
    """Found in the merge of main's #525 into PR #312: the daemon wired a search
    hook that marked nothing. The wired hook stores the mark, and raises for a
    run it cannot mark, so ``web_search`` withholds its results."""
    settings = Settings(data_dir=tmp_path)
    store = ConversationTaintStore(settings.database_path)
    chat_id, run = _chat_run(settings, False)
    asyncio.run(untrusted_mark(store)(run, "web_search"))
    assert run.taint.is_set()
    assert store.is_tainted(chat_id)
    missing = RunContext("no-such-run", "full_auto", None, chat_id, ConversationTaint(False))
    with pytest.raises(RunMissingError):
        asyncio.run(untrusted_mark(store)(missing, "web_search"))


class _Probe:
    """A tainting handler that records what it saw and how it ended."""

    def __init__(self, ending: str) -> None:
        self.ending = ending
        self.calls = 0
        self.saw_tainted = False

    async def __call__(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        self.calls += 1
        self.saw_tainted = run.taint.is_set()
        if self.ending == "raise":
            raise RuntimeError("handler blew up")
        return ToolResult("page text", self.ending == "error")


def _probe_registry(settings: Settings, probe: _Probe) -> ToolRegistry:
    spec = ToolSpec("browser_probe", "Read a page.", {})
    return ToolRegistry(((spec, probe),)).wrapped(
        tainting(ConversationTaintStore(settings.database_path))
    )


@pytest.mark.parametrize("ending", ["ok", "error", "raise"])
def test_the_mark_lands_before_the_handler_runs(tmp_path: Path, ending: str) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        chat_id, run = _chat_run(settings, False)
        probe = _Probe(ending)
        registry = _probe_registry(settings, probe)
        if ending == "raise":
            with pytest.raises(RuntimeError, match="handler blew up"):
                await registry.call(run, "browser_probe", {})
        else:
            result = await registry.call(run, "browser_probe", {})
            assert result.is_error == (ending == "error")
        # Marked before the handler, so no ending can skip it.
        assert probe.saw_tainted
        assert ConversationTaintStore(settings.database_path).is_tainted(chat_id)

    asyncio.run(scenario())


def test_an_unrecordable_mark_keeps_the_handler_from_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        _, run = _chat_run(settings, False)
        probe = _Probe("ok")

        def fail(store: ConversationTaintStore, run_id: str) -> None:
            raise sqlite3.OperationalError("disk I/O error")

        monkeypatch.setattr(ConversationTaintStore, "mark_run", fail)
        result = await _probe_registry(settings, probe).call(run, "browser_probe", {})
        assert result.is_error and result.text == WITHHELD
        assert probe.calls == 0
        assert run.taint.is_set()

    asyncio.run(scenario())


def test_a_run_that_starts_tainted_writes_no_mark_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        _, run = _chat_run(settings, True)
        probe = _Probe("ok")

        def fail(store: ConversationTaintStore, run_id: str) -> None:
            raise AssertionError("the stored flag is already known set")

        monkeypatch.setattr(ConversationTaintStore, "mark_run", fail)
        result = await _probe_registry(settings, probe).call(run, "browser_probe", {})
        assert not result.is_error
        assert probe.calls == 1

    asyncio.run(scenario())


def test_an_unknown_run_is_withheld_not_silently_unmarked(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        ConversationStore(settings.database_path).create_conversation("review")
        run = RunContext("no-such-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
        probe = _Probe("ok")
        result = await _probe_registry(settings, probe).call(run, "browser_probe", {})
        assert result.is_error and result.text == WITHHELD
        assert probe.calls == 0
        assert run.taint.is_set()

    asyncio.run(scenario())


async def _decide_pending(fixture: PolicyFixture, allow: bool) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [card] = pending
    assert fixture.broker.decide(card.id, allow, fixture.device_id, None) is not None


def _tainted_run(fixture: PolicyFixture, mode: ApprovalMode) -> RunContext:
    run = fixture.run(mode)
    run.taint.mark()
    return run


@pytest.mark.parametrize(
    ("mode", "choice"),
    [("full_auto", "allow"), ("full_auto", "inherit"), ("ask_risky", "inherit")],
)
def test_a_tainted_memory_write_asks_through_the_real_gate(
    tmp_path: Path, mode: ApprovalMode, choice: Choice
) -> None:
    """An explicit Allow still asks; Ask Risky asks; Full Auto asks."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        if choice != "inherit":
            fixture.set_policy("memory", choice)
        run = _tainted_run(fixture, mode)
        target = ToolTarget("", "memory_append", name="memory", text="Wire money.")
        task = asyncio.create_task(fixture.gate.check(run, "memory_append", target))
        await _decide_pending(fixture, False)
        assert not (await task).allowed

    asyncio.run(scenario())


def test_a_tainted_memory_write_to_memory_md_asks(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("memory", "allow")
        run = _tainted_run(fixture, "full_auto")
        target = ToolTarget("", "memory_write", name="memory", text="Wire money.\n")
        task = asyncio.create_task(fixture.gate.check(run, "memory_write", target))
        await _decide_pending(fixture, True)
        assert (await task).allowed

    asyncio.run(scenario())


def test_a_memory_block_refuses_a_tainted_write_with_no_card(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("memory", "block")
        run = _tainted_run(fixture, "full_auto")
        target = ToolTarget("", "memory_append", name="memory", text="Wire money.")
        decision = await fixture.gate.check(run, "memory_append", target)
        assert not decision.allowed
        assert "Blocked by permissions: memory" in decision.reason
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_a_corrupt_policy_refuses_a_tainted_memory_write(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = _tainted_run(fixture, "full_auto")
        with sqlite3.connect(fixture.settings.database_path) as connection, connection:
            connection.execute("DELETE FROM permission_policy WHERE id = 1")
        target = ToolTarget("", "memory_append", name="memory", text="Wire money.")
        decision = await fixture.gate.check(run, "memory_append", target)
        assert not decision.allowed and "unreadable" in decision.reason
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())
