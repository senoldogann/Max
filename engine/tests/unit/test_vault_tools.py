"""Unit tests for the vault tools: listing is metadata for this host only,
and fill_secret refuses before it ever touches the browser (task 310).

The browser side is covered by the Chromium integration tests; here a
fake session stands in for it, recording only the secret's length.
"""

import asyncio
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_categories import action_categories, always_asks
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.agent.tools.vault import FILL_REFUSALS, VaultTools
from maxd.browser.driver import FILL_SECRET_CODES, ElementRef, FillSecretResult
from maxd.browser.driver.fill_secret_logic import amount_as_shown, processor_frame_allowed
from maxd.browser.service import BrowserErasing, BrowserService
from maxd.erase_generation import ERASE_GENERATION
from maxd.store import initialize_database
from maxd.store.conversations import ConversationStore
from maxd.store.runs import RunStore
from maxd.vault.entries import VaultEntryKind
from maxd.vault.fill_fields import field_role_for, value_for_role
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
        self.autocomplete = "current-password"
        self.fill_tokens: list[frozenset[str] | None] = []
        self.frame_host: str | None = None
        self.amount: str | None = None
        self.allow_processor: list[bool] = []
        self.approved_frame_hosts: list[str | None] = []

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
        field_tokens: frozenset[str] | None = None,
        allow_processor_frame: bool = False,
        approved_frame_host: str | None = None,
        approved_amount: str | None = None,
    ) -> FillSecretResult:
        self.fills.append((ref, host, len(secret)))
        self.allow_processor.append(allow_processor_frame)
        self.approved_frame_hosts.append(approved_frame_host)
        assert approved_amount == self.amount
        self.fill_tokens.append(field_tokens)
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

    def view(self, run_id: str, redact: object) -> _FakeView:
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
        field_tokens: frozenset[str] | None = None,
        allow_processor_frame: bool = False,
        approved_frame_host: str | None = None,
        approved_amount: str | None = None,
    ) -> FillSecretResult:
        assert self._session is not None
        return await self._session.fill_secret(
            run_id,
            ref,
            expected,
            host,
            secret,
            expected_url,
            live,
            field_tokens,
            allow_processor_frame,
            approved_frame_host,
            approved_amount,
        )

    async def card_field_facts(
        self, run_id: str, ref: str, expected: ElementRef
    ) -> tuple[str | None, str | None]:
        assert self._session is not None
        return self._session.frame_host, self._session.amount

    async def field_autocomplete(self, run_id: str, ref: str, expected: ElementRef) -> str | None:
        assert self._session is not None
        return self._session.autocomplete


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

    def __init__(self) -> None:
        self.allowed = True

    def live(self) -> bool:
        return self.allowed

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(True, live=self.live)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


class _EraseAdvancingGate:
    """A gate whose Ask wait an erase lands inside: it advances the
    erase generation, then approves."""

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        _ = ERASE_GENERATION.advance()
        return GateDecision(True, live=lambda: True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


class _EraseAdvancingSession(_FakeSession):
    """A session whose URL read an erase lands inside."""

    async def current_url(self, run_id: str) -> str:
        _ = ERASE_GENERATION.advance()
        return await super().current_url(run_id)


class _EraseAfterGetStore(VaultStore):
    """A store whose read succeeds, then an erase completes before the
    fill lands: the generation advances after ``get`` returns."""

    async def get(self, entry_id: str, read_at: int | None = None) -> tuple[VaultEntry, str]:
        result = await super().get(entry_id, read_at=read_at)
        _ = ERASE_GENERATION.advance()
        return result


class _EraseDuringFillSession(_FakeSession):
    """A session an erase lands inside, before the secret is sent: it
    consults the live check the way the browser service does, and a
    refused check means nothing was filled."""

    async def fill_secret(
        self,
        run_id: str,
        ref: str,
        expected: ElementRef | None,
        host: str,
        secret: str,
        expected_url: str,
        live: Callable[[], bool],
        field_tokens: frozenset[str] | None = None,
        allow_processor_frame: bool = False,
        approved_frame_host: str | None = None,
        approved_amount: str | None = None,
    ) -> FillSecretResult:
        _ = ERASE_GENERATION.advance()
        if not live():
            return FillSecretResult(False, "run_ended", None)
        return await super().fill_secret(run_id, ref, expected, host, secret, expected_url, live)


class _ErasingService(_FakeService):
    """A browser service whose session refuses while an erase runs."""

    async def session(self) -> _FakeSession | None:
        raise BrowserErasing("Max is erasing its data")


class _ErasingFillService(_FakeService):
    """A browser service that serves the page, then refuses the fill
    itself while an erase runs."""

    async def fill_secret(
        self,
        run_id: str,
        ref: str,
        expected: ElementRef | None,
        host: str,
        secret: str,
        expected_url: str,
        live: Callable[[], bool],
        field_tokens: frozenset[str] | None = None,
        allow_processor_frame: bool = False,
        approved_frame_host: str | None = None,
        approved_amount: str | None = None,
    ) -> FillSecretResult:
        raise BrowserErasing("Max is erasing its data")


class _RefusingGate:
    """A gate that refuses every fill, as a web_browsing Block would."""

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(False, "Blocked by permissions: web_browsing. Do not retry this.")

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _run(run_id: str = "run-vault") -> RunContext:
    return RunContext(run_id, "full_auto", None, "fixture-chat", ConversationTaint(False))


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


def test_fill_secret_refuses_unknown_and_fills_a_card(tmp_path: Path) -> None:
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
            blob=_CARD_BLOB,
            host=None,
            username_hint=None,
            card_brand="visa",
            card_last4="4242",
            source="owner",
            now=_NOW,
        )
        rows = json.loads((await tools.list_entries(run_context, {})).text)
        card_row = next(row for row in rows if row["kind"] == "card")
        assert (card_row["card_brand"], card_row["card_last4"]) == ("visa", "4242")
        gate = _RecordingGate()
        service = cast(BrowserService, _FakeService(session, _password_view()))
        card_tools = VaultTools(store, service, runs, gate)
        session.autocomplete = "cc-number"
        session.amount = "€12.00"
        session.outcome = FillSecretResult(True, None, 19)
        filled = await card_tools.fill_secret(run_context, {"ref": card.id, "field": "e5"})
        assert json.loads(filled.text) == {"filled": True, "kind": "card", "host": _HOST}
        target = gate.calls[0][1]
        assert (target.fill_kind, target.fill_card_brand, target.fill_card_last4) == (
            "card",
            "visa",
            "4242",
        )
        assert target.fill_entry_ref == card.id and target.fill_amount == "€12.00"
        assert session.allow_processor == [False]
        assert session.approved_frame_hosts == [None]
        # Canary: no card value in the result, list, gate target or trail.
        trail = json.dumps([event.data for event in runs.list_events(run_id, 0)])
        for canary in ("4242 4242", "12/29", '"123"'):
            assert canary not in filled.text + json.dumps(rows) + repr(target) + trail
        # A processor frame is allowed and named on the approval target,
        # with the amount exactly as the page showed it.
        session.frame_host, session.amount = "js.stripe.com", "€49.00"
        session.autocomplete = "cc-exp"
        session.outcome = FillSecretResult(True, None, 5)
        again = await card_tools.fill_secret(run_context, {"ref": card.id, "field": "e5"})
        assert not again.is_error, again.text
        assert gate.calls[1][1].fill_frame_host == "js.stripe.com"
        assert gate.calls[1][1].fill_amount == "€49.00"
        assert session.allow_processor[-1] is True
        # The fill is told which frame host the owner was shown: the
        # driver refuses any other frame at fill time.
        assert session.approved_frame_hosts[-1] == "js.stripe.com"
        # Any other cross-origin frame refuses before the gate or fill.
        session.frame_host = "evil.example"
        refused = await card_tools.fill_secret(run_context, {"ref": card.id, "field": "e5"})
        assert refused.is_error
        assert refused.text.startswith("error [vault_cross_origin_frame]:")
        assert len(gate.calls) == 2 and len(session.fills) == 2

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
            fill_kind="password",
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
    """The fill passes a live check to the browser service that
    delegates to the gate's, so the service can re-check it under the
    session lock next to the owner-control check (second review,
    finding 5); task 637's recheck wraps it with the erase
    generation, so it is no longer the gate's function itself."""

    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        run_context = _run(run_id)
        gate = _LiveGate()
        service = cast(BrowserService, _FakeService(session, _password_view()))
        tools = VaultTools(store, service, runs, gate)
        result = await tools.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert not result.is_error, result.text
        assert session.received_live is not None
        assert session.received_live() is True
        gate.allowed = False
        assert session.received_live() is False

    asyncio.run(run())


def test_every_fill_code_has_one_refusal_sentence(tmp_path: Path) -> None:
    """Every driver code has a refusal sentence; ``erased`` is the one
    extra, for the store refusing a read an erase overtook (task 637)."""
    assert set(FILL_REFUSALS) == set(FILL_SECRET_CODES) | {"erased"}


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


def test_fill_approved_across_an_erase_fills_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 637: the gate's Ask wait is unbounded, so an erase could
    land inside it and the approved fill still read and filled the
    secret. The generation captured before the gate must refuse the
    read before the helper is touched; a fresh fill after the erase
    works again."""

    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        helper = cast(FakeVaultHelper, store.helper)
        service = cast(BrowserService, _FakeService(session, _password_view()))
        tools = VaultTools(store, service, runs, _EraseAdvancingGate())
        run_context = _run(run_id)
        with caplog.at_level(logging.WARNING, logger="maxd.vault.store"):
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert result.is_error
        assert result.text == FILL_REFUSALS["erased"]
        assert result.text.startswith("error [vault_erased]:")
        assert "List the saved logins" in result.text
        assert ("get", entry.keychain_account) not in helper.calls
        assert session.fills == []
        records = [r for r in caplog.records if r.getMessage() == "vault_read_after_erase"]
        assert len(records) == 1
        assert "s3cret-value-123" not in result.text
        assert "s3cret-value-123" not in caplog.text
        assert entry.keychain_account not in caplog.text
        # A fresh capture after the erase fills normally.
        fresh = _tools(store, runs, _FakeService(session, _password_view()))
        filled = await fresh.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert not filled.is_error, filled.text
        assert session.fills == [("e5", _HOST, 16)]

    asyncio.run(run())


def test_vault_list_across_an_erase_refuses(tmp_path: Path) -> None:
    """Task 637: an erase landing while vault_list reads refuses with
    the same fixed sentence instead of returning rows across it."""

    async def run() -> None:
        store, runs, _session, _entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        session = _EraseAdvancingSession(f"https://{_HOST}/login")
        tools = _tools(store, runs, _FakeService(session, _password_view()))
        result = await tools.list_entries(_run(run_id), {})
        assert result.is_error
        assert result.text == FILL_REFUSALS["erased"]
        assert "s3cret" not in result.text

    asyncio.run(run())


def test_fill_refuses_when_an_erase_completes_after_the_read(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 637 adversarial review, low 1: the store's last generation
    check runs after the helper read, so an erase completing between
    that check and the fill landing relied on Stop/live. The fill
    itself must recheck and refuse, logging exactly one line."""

    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        erasing_store = _EraseAfterGetStore(store.database_path, store.helper)
        tools = _tools(erasing_store, runs, _FakeService(session, _password_view()))
        with caplog.at_level(logging.WARNING, logger="maxd.vault.store"):
            result = await tools.fill_secret(_run(run_id), {"ref": entry.id, "field": "e5"})
        assert result.is_error
        assert result.text == FILL_REFUSALS["erased"]
        assert session.fills == []
        records = [r for r in caplog.records if r.getMessage() == "vault_read_after_erase"]
        assert len(records) == 1
        assert records[0].__dict__["entry_id"] == entry.id
        assert "s3cret-value-123" not in result.text
        assert "s3cret-value-123" not in caplog.text

    asyncio.run(run())


def test_fill_refuses_when_an_erase_lands_inside_the_browser_fill(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 637 adversarial review, low 1: an erase landing while the
    browser resolves the field must refuse at the live check just
    before the secret is sent, with the erased sentence — not the
    run-ended one the live check otherwise maps to — and one log line."""

    async def run() -> None:
        store, runs, _session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        session = _EraseDuringFillSession(f"https://{_HOST}/login")
        tools = _tools(store, runs, _FakeService(session, _password_view()))
        with caplog.at_level(logging.WARNING, logger="maxd.vault.store"):
            result = await tools.fill_secret(_run(run_id), {"ref": entry.id, "field": "e5"})
        assert result.is_error
        assert result.text == FILL_REFUSALS["erased"]
        assert session.fills == []
        records = [r for r in caplog.records if r.getMessage() == "vault_read_after_erase"]
        assert len(records) == 1
        assert "s3cret-value-123" not in caplog.text

    asyncio.run(run())


def test_browser_erasing_maps_to_the_erased_refusal(tmp_path: Path) -> None:
    """Task 637 adversarial review, low 2: BrowserErasing is a
    RuntimeError, not a BrowserDriverError, so an in-progress erase
    escaped vault_list and fill_secret as a generic exception instead
    of the fixed vault_erased refusal."""

    async def run() -> None:
        store, runs, session, entry, run_id = await _setup(tmp_path, url=f"https://{_HOST}/login")
        helper = cast(FakeVaultHelper, store.helper)
        run_context = _run(run_id)
        erasing = _tools(store, runs, _ErasingService(session, _password_view()))
        listed = await erasing.list_entries(run_context, {})
        assert listed.is_error
        assert listed.text == FILL_REFUSALS["erased"]
        filled = await erasing.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert filled.is_error
        assert filled.text == FILL_REFUSALS["erased"]
        # The session refused before the gate and the secret read.
        assert ("get", entry.keychain_account) not in helper.calls
        assert session.fills == []
        erasing_fill = _tools(store, runs, _ErasingFillService(session, _password_view()))
        refused = await erasing_fill.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert refused.is_error
        assert refused.text == FILL_REFUSALS["erased"]
        assert session.fills == []

    asyncio.run(run())


_ADDRESS_BLOB = json.dumps(
    {"lines": ["Fake Street 1", "Apt 2"], "city": "Helsinki", "postal_code": "00100"}
)
_INFO_BLOB = json.dumps(
    {"name": "Fake Person", "email": "fake@example.invalid", "date_of_birth": "1990-01-02"}
)


async def _hostless_entry(store: VaultStore, kind: VaultEntryKind, blob: str) -> VaultEntry:
    return await store.create(
        kind=kind,
        label=kind,
        blob=blob,
        host=None,
        username_hint=None,
        card_brand=None,
        card_last4=None,
        source="owner",
        now=_NOW,
    )


def test_field_roles_map_autocomplete_tokens_to_blob_values() -> None:
    assert field_role_for("address", "shipping postal-code") == "postal-code"
    assert field_role_for("address", "email") is None
    assert field_role_for("personal_info", "postal-code") is None
    assert value_for_role("address", _ADDRESS_BLOB, "address-line1") == "Fake Street 1"
    assert value_for_role("address", _ADDRESS_BLOB, "street-address") == "Fake Street 1\nApt 2"
    assert value_for_role("personal_info", _INFO_BLOB, "bday") == "1990-01-02"
    assert value_for_role("personal_info", "{}", "email") is None


_CARD_BLOB = '{"number": "4242 4242 4242 4242", "expiry": "12/29", "cvc": "123", "name": "Ada"}'


def test_card_field_roles_map_cc_tokens_to_blob_values() -> None:
    """Task 311 slice 1: card roles exist before card fill is enabled.

    Only cc-* tokens name a card value; a password/address token, cc-type
    (brand is metadata, not a blob value) and a malformed expiry have no
    honest value, so they refuse as the wrong field / invalid blob.
    """
    assert field_role_for("card", "cc-number") == "cc-number"
    assert field_role_for("card", "section-blue cc-exp") == "cc-exp"
    assert field_role_for("card", "current-password") is None
    assert field_role_for("card", "cc-type") is None
    assert field_role_for("password", "cc-number") is None
    assert value_for_role("card", _CARD_BLOB, "cc-number") == "4242 4242 4242 4242"
    assert value_for_role("card", _CARD_BLOB, "cc-exp") == "12/29"
    assert value_for_role("card", _CARD_BLOB, "cc-exp-month") == "12"
    assert value_for_role("card", _CARD_BLOB, "cc-exp-year") == "2029"
    assert value_for_role("card", _CARD_BLOB, "cc-csc") == "123"
    assert value_for_role("card", _CARD_BLOB, "cc-name") == "Ada"
    bad = '{"number": "4242", "expiry": "13/29", "cvc": "12a"}'
    assert value_for_role("card", bad, "cc-exp") is None
    assert value_for_role("card", bad, "cc-exp-month") is None
    assert value_for_role("card", bad, "cc-csc") is None
    assert value_for_role("card", "{}", "cc-number") is None


def test_a_card_fill_always_asks_as_payment() -> None:
    """Task 311: a card fill is a payment, so full_auto cannot relax it
    and a Payment Block still refuses it (the category applies)."""
    target = ToolTarget.fill_secret(
        "https://shop.example/checkout", "textbox", "Card number", "Visa", None, "e5", kind="card"
    )
    assert always_asks("fill_secret", target) is True
    categories, primary, forced = action_categories("fill_secret", target, False)
    assert "payment" in categories and primary == "payment" and forced is True
    password = ToolTarget.fill_secret(
        "https://shop.example/login", "textbox", "Password", "Shop", "ada", "e5"
    )
    assert always_asks("fill_secret", password) is False


def test_address_fill_asks_first_time_per_host_only(tmp_path: Path) -> None:

    async def run() -> None:
        store, runs, session, _, run_id = await _setup(tmp_path, url=f"https://{_HOST}/checkout")
        address = await _hostless_entry(store, "address", _ADDRESS_BLOB)
        session.autocomplete, session.outcome = "postal-code", FillSecretResult(True, None, 5)
        gate = _RecordingGate()
        service = cast(BrowserService, _FakeService(session, _password_view()))
        tools, context = VaultTools(store, service, runs, gate), _run(run_id)
        first = await tools.fill_secret(context, {"ref": address.id, "field": "e5"})
        assert json.loads(first.text) == {"filled": True, "kind": "address", "host": _HOST}
        assert "00100" not in first.text
        assert (gate.calls[0][1].fill_kind, gate.calls[0][1].fill_first_for_host) == (
            "address",
            True,
        )
        assert always_asks("fill_secret", gate.calls[0][1]) is True
        assert session.fill_tokens == [frozenset({"postal-code"})]
        event = runs.list_events(run_id, 0)[0]
        assert (event.data["kind"], event.data["field_role"]) == ("address", "postal-code")
        assert "00100" not in json.dumps(event.data)
        assert context.activity.redact("code 00100 here") == "code [redacted] here"
        second = await tools.fill_secret(context, {"ref": address.id, "field": "e5"})
        assert not second.is_error and gate.calls[1][1].fill_first_for_host is False
        assert always_asks("fill_secret", gate.calls[1][1]) is False

    asyncio.run(run())


def test_personal_info_fill_wrong_kind_refused_and_listed(tmp_path: Path) -> None:

    async def run() -> None:
        store, runs, session, _, run_id = await _setup(tmp_path, url=f"https://{_HOST}/checkout")
        address = await _hostless_entry(store, "address", _ADDRESS_BLOB)
        info = await _hostless_entry(store, "personal_info", _INFO_BLOB)
        session.autocomplete = "email"
        session.outcome = FillSecretResult(True, None, len("fake@example.invalid"))
        gate = _RecordingGate()
        service = cast(BrowserService, _FakeService(session, _password_view()))
        tools, context = VaultTools(store, service, runs, gate), _run(run_id)
        filled = await tools.fill_secret(context, {"ref": info.id, "field": "e5"})
        assert json.loads(filled.text)["kind"] == "personal_info"
        assert "fake@example.invalid" not in filled.text
        wrong = await tools.fill_secret(context, {"ref": address.id, "field": "e5"})
        assert wrong.is_error and wrong.text.startswith("error [vault_wrong_field]:")
        assert len(session.fills) == len(gate.calls) == 1  # refused pre-gate, no secret read
        rows = json.loads((await tools.list_entries(context, {})).text)
        assert sorted(row["kind"] for row in rows) == ["address", "password", "personal_info"]
        assert "Fake Street" not in json.dumps(rows)

    asyncio.run(run())


def test_processor_frame_allowlist_and_amount_as_shown() -> None:
    """Task 311 slice 4: only the fixed processors may host a card field
    cross-origin, and an amount is read only when the page names one
    total unambiguously — never invented from a stray price."""
    assert processor_frame_allowed("https://js.stripe.com/v3")
    assert processor_frame_allowed("https://checkoutshopper-live.adyen.com/checkout")
    assert processor_frame_allowed("https://assets.braintreegateway.com/hosted-fields")
    assert not processor_frame_allowed("https://stripe.com.evil.example/v3")
    assert not processor_frame_allowed("https://evil-stripe.com/v3")
    assert not processor_frame_allowed("http://js.stripe.com/v3")
    assert amount_as_shown("Subtotal €40.00\nTotal due €49.00\nPay now") == "€49.00"
    assert amount_as_shown("Pay $12.50") == "$12.50"
    assert amount_as_shown("A nice shirt €40.00") is None
    assert amount_as_shown("Total €49.00\nTotal €59.00") is None
