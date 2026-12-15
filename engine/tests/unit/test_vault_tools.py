"""Unit tests for the vault tools: listing is metadata for this host only,
and fill_secret refuses before it ever touches the browser (task 310).

The browser side is covered by the Chromium integration tests; here a
fake session stands in for it, recording only the secret's length.
"""

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.agent.tools.vault import FILL_REFUSALS, VaultTools
from maxd.browser.driver import FILL_SECRET_CODES, ElementRef, FillSecretResult
from maxd.browser.service import BrowserService
from maxd.store import initialize_database
from maxd.store.conversations import ConversationStore
from maxd.store.runs import RunStore
from maxd.vault.store import VaultEntry, VaultStore
from support.fake_vault_helper import FakeVaultHelper
from support.gates import FullAutoGate

_HOST = "127.0.0.1"
_BLOB = '{"password": "s3cret-value-123"}'
_NOW = "2026-12-12T04:30:00+00:00"


class _FakeSession:
    def __init__(self, url: str) -> None:
        self.url = url
        self.outcome = FillSecretResult(True, None, 16)
        #: What the last fill call received: (ref, host, secret length).
        self.fills: list[tuple[str, str, int]] = []
        #: The URL the gate judged, as the last fill call received it.
        self.received_url: str | None = None
        #: The live check the last fill call received.
        self.received_live: Callable[[], bool] | None = None

    async def current_url(self, run_id: str) -> str:
        return self.url

    async def fill_secret(
        self,
        run_id: str,
        ref: str,
        expected: ElementRef | None,
        host: str,
        secret: str,
        expected_url: str,
        live: Callable[[], bool],
    ) -> FillSecretResult:
        self.fills.append((ref, host, len(secret)))
        self.received_url = expected_url
        self.received_live = live
        return self.outcome


class _FakeView:
    def __init__(self, refs: dict[str, ElementRef]) -> None:
        self._refs = refs

    def issued_ref(self, ref: str) -> ElementRef | None:
        return self._refs.get(ref)


class _FakeService:
    def __init__(self, session: _FakeSession | None, view: _FakeView) -> None:
        self._session = session
        self._view = view
        self._locks: dict[str, asyncio.Lock] = {}
        self.engine_ports = frozenset({8770, 8771})

    def has_tab(self, run_id: str) -> bool:
        return self._session is not None

    def actions(self, run_id: str) -> asyncio.Lock:
        lock = self._locks.get(run_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[run_id] = lock
        return lock

    def view(self, run_id: str) -> _FakeView:
        return self._view

    async def session(self) -> _FakeSession | None:
        return self._session

    async def fill_secret(
        self,
        run_id: str,
        ref: str,
        expected: ElementRef | None,
        host: str,
        secret: str,
        expected_url: str,
        live: Callable[[], bool],
    ) -> FillSecretResult:
        assert self._session is not None
        return await self._session.fill_secret(
            run_id, ref, expected, host, secret, expected_url, live
        )


def _password_view() -> _FakeView:
    return _FakeView({"e5": ElementRef(role="textbox", name="Password")})


async def _setup(
    tmp_path: Path, *, url: str
) -> tuple[VaultStore, RunStore, _FakeSession, VaultEntry, str]:
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    helper = FakeVaultHelper(protocol_version=1)
    store = VaultStore(database_path, helper)
    entry = await store.create(
        kind="password",
        label="Shop login",
        blob=_BLOB,
        host=_HOST,
        username_hint="ada",
        card_brand=None,
        card_last4=None,
        source="owner",
        now=_NOW,
    )
    await store.create(
        kind="password",
        label="Other site",
        blob=_BLOB,
        host="other.example",
        username_hint=None,
        card_brand=None,
        card_last4=None,
        source="owner",
        now=_NOW,
    )
    runs = RunStore(database_path)
    conversation = ConversationStore(database_path).create_conversation(None)
    run = runs.create_run(conversation.id)
    return store, runs, _FakeSession(url), entry, run.id


def _tools(store: VaultStore, runs: RunStore, service: _FakeService) -> VaultTools:
    return VaultTools(store, cast(BrowserService, service), runs, FullAutoGate())


class _RecordingGate:
    """A gate that allows and records what it was asked about."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ToolTarget]] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.calls.append((tool, target))
        return GateDecision(True, live=lambda: True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


class _LiveGate:
    """A gate that allows and carries a live check the run can end."""

    def live(self) -> bool:
        return True

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(True, live=self.live)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


class _RefusingGate:
    """A gate that refuses every fill, as a web_browsing Block would."""

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(False, "Blocked by permissions: web_browsing. Do not retry this.")

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _run(run_id: str = "run-vault") -> RunContext:
    return RunContext(run_id, "full_auto", None, "fixture-chat")


def test_vault_list_shows_only_this_hosts_metadata(tmp_path: Path) -> None:
    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        tools = _tools(store, runs, _FakeService(session, _password_view()))
        result = await tools.list_entries(_run(run_id), {})
        assert not result.is_error
        rows = json.loads(result.text)
        assert len(rows) == 1
        assert rows[0]["ref"] == entry.id
        assert rows[0]["kind"] == "password"
        assert rows[0]["host"] == _HOST
        assert rows[0]["username_hint"] == "ada"
        assert "s3cret" not in result.text

    asyncio.run(run())


def test_vault_list_folds_the_page_host_like_a_browser(tmp_path: Path) -> None:
    """review-553 finding 1: the list compared the page's IDNA 2003 host
    with the entry's host, so a browser-folded spelling of the same site
    listed no saved login."""

    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(
            tmp_path, url=f"https://{_HOST}\u3164/login"
        )
        tools = _tools(store, runs, _FakeService(session, _password_view()))
        result = await tools.list_entries(_run(run_id), {})
        assert not result.is_error
        rows = json.loads(result.text)
        assert [row["ref"] for row in rows] == [entry.id]

    asyncio.run(run())


def test_vault_list_with_no_tab_or_no_entries_says_so(tmp_path: Path) -> None:
    async def run() -> None:
        store, runs, session, _, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        run_context = _run(run_id)
        no_tab = _tools(store, runs, _FakeService(None, _password_view()))
        assert (await no_tab.list_entries(run_context, {})).text == "Open a page first."
        other_host = _tools(
            store, runs, _FakeService(_FakeSession("https://nobody.example/"), _password_view())
        )
        assert (await other_host.list_entries(run_context, {})).text == (
            "No saved logins for this site."
        )
        assert session.url == f"https://{_HOST}/login"

    asyncio.run(run())


def test_fill_secret_success_returns_only_filled_kind_host(tmp_path: Path) -> None:
    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        tools = _tools(store, runs, _FakeService(session, _password_view()))
        run_context = _run(run_id)
        result = await tools.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert not result.is_error
        assert json.loads(result.text) == {"filled": True, "kind": "password", "host": _HOST}
        assert session.fills == [("e5", _HOST, 16)]
        # The URL the gate judged travels into the fill (item 5).
        assert session.received_url == f"https://{_HOST}/login"
        # The trail records the fill and its length, never the value.
        events = runs.list_events(run_context.run_id, 0)
        assert len(events) == 1
        assert events[0].type == "vault_fill"
        assert events[0].data["length"] == 16
        assert events[0].data["host"] == _HOST
        assert "s3cret" not in json.dumps(events[0].data)
        # The run now redacts the filled value from later strings.
        assert run_context.activity.redact("leaked s3cret-value-123 here") == (
            "leaked [redacted] here"
        )

    asyncio.run(run())


def test_fill_secret_refuses_an_unknown_entry_and_a_card(tmp_path: Path) -> None:
    async def run() -> None:
        store, runs, session, _, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        tools = _tools(store, runs, _FakeService(session, _password_view()))
        run_context = _run(run_id)
        unknown = await tools.fill_secret(run_context, {"ref": "vault_nope", "field": "e5"})
        assert unknown.is_error
        assert unknown.text.startswith("error [vault_unknown_entry]:")
        assert session.fills == []
        card = await store.create(
            kind="card",
            label="Card",
            blob='{"number": "4242424242424242"}',
            host=None,
            username_hint=None,
            card_brand="visa",
            card_last4="4242",
            source="owner",
            now=_NOW,
        )
        refused = await tools.fill_secret(run_context, {"ref": card.id, "field": "e5"})
        assert refused.is_error
        assert refused.text.startswith("error [vault_wrong_kind]:")
        assert session.fills == []

    asyncio.run(run())


def test_fill_secret_refuses_a_stale_field_ref_before_the_vault(tmp_path: Path) -> None:
    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        tools = _tools(store, runs, _FakeService(session, _password_view()))
        result = await tools.fill_secret(_run(run_id), {"ref": entry.id, "field": "e99"})
        assert result.is_error
        assert "latest browser view" in result.text
        assert session.fills == []

    asyncio.run(run())


def test_fill_secret_maps_a_driver_refusal_to_a_fixed_code(tmp_path: Path) -> None:
    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        tools = _tools(store, runs, _FakeService(session, _password_view()))
        session.outcome = FillSecretResult(False, "host_mismatch", None)
        result = await tools.fill_secret(_run(run_id), {"ref": entry.id, "field": "e5"})
        assert result.is_error
        assert result.text.startswith("error [vault_host_mismatch]:")
        assert "s3cret" not in result.text

    asyncio.run(run())


def test_fill_secret_goes_through_the_gate_before_the_browser(tmp_path: Path) -> None:
    """A fill asks the gate about the top-level host, and a refusal fills nothing.

    The gate is checked before the secret is read from the helper, so a
    Block never touches the vault or the browser.
    """

    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        run_context = _run(run_id)
        recording = _RecordingGate()
        service = cast(BrowserService, _FakeService(session, _password_view()))
        tools = VaultTools(store, service, runs, recording)
        result = await tools.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert not result.is_error
        # The gate target names the saved login for the card (task 359):
        # entry label, username and field ref, never the secret.
        expected = ToolTarget(
            f"https://{_HOST}/login",
            "fill_secret",
            "textbox",
            "Password",
            fill_entry_label="Shop login",
            fill_username="ada",
            fill_field_ref="e5",
        )
        assert recording.calls == [("fill_secret", expected)]
        refusing = VaultTools(store, service, runs, _RefusingGate())
        session.fills.clear()
        refused = await refusing.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert refused.is_error
        assert refused.text.startswith("Blocked by permissions: web_browsing.")
        assert session.fills == []
        # An entry for another host refuses before the gate is asked,
        # so an Ask card can never name this site while the fill
        # lands on another (third review, item 5).
        other = next(e for e in await store.list_entries() if e.host == "other.example")
        recording.calls.clear()
        mismatch = await tools.fill_secret(run_context, {"ref": other.id, "field": "e5"})
        assert mismatch.is_error
        assert mismatch.text.startswith("error [vault_host_mismatch]:"), mismatch.text
        assert recording.calls == []
        assert session.fills == []

    asyncio.run(run())


def test_fill_secret_passes_the_gate_live_check_to_the_browser(tmp_path: Path) -> None:
    """The fill passes the gate's live check through to the browser
    service, so the service can re-check it under the session lock
    next to the owner-control check (second review, finding 5)."""

    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        run_context = _run(run_id)
        gate = _LiveGate()
        service = cast(BrowserService, _FakeService(session, _password_view()))
        tools = VaultTools(store, service, runs, gate)
        result = await tools.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert not result.is_error, result.text
        assert session.received_live is not None
        assert session.received_live == gate.live
        assert session.received_live() is True

    asyncio.run(run())


def test_every_fill_code_has_one_refusal_sentence(tmp_path: Path) -> None:
    """The driver's fixed codes and the tool's refusal sentences cover each other exactly."""
    assert set(FILL_REFUSALS) == set(FILL_SECRET_CODES)


def test_the_registry_redacts_a_filled_secret_from_later_results() -> None:
    """A tool result that echoes the page — value included — comes back redacted."""

    async def echo(run: RunContext, arguments: JsonObject) -> ToolResult:
        return ToolResult("the page says s3cret-value-123", False)

    async def run() -> None:
        registry = ToolRegistry(((ToolSpec("echo", "echo", {"type": "object"}), echo),))
        run_context = _run()
        run_context.activity.add_secret("s3cret-value-123")
        result = await registry.call(run_context, "echo", {})
        assert result.text == "the page says [redacted]"

    asyncio.run(run())
