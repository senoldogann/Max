"""A screenshot is refused when its secret-field mask cannot be built (task 310).

The tool path is the same one the integration test exercises for the
happy path; here the snapshot read fails, so the tool must refuse
instead of taking the screenshot unmasked (finding 11). The lazy
browser re-opens a blank tab when a page closes, so a failing
snapshot cannot be arranged against a real browser — the failure is
injected with a session that raises.
"""

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import cast

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.upload_read import UploadFiles
from maxd.agent.tools.vault import VaultTools
from maxd.browser.driver import BrowserDriverError, ElementRef, FillSecretResult
from maxd.browser.driver.check_logic import CheckOutcome, Reading
from maxd.browser.driver.types import Screenshot
from maxd.browser.service import BrowserService
from maxd.browser.view import ViewToken
from maxd.store import initialize_database
from maxd.store.conversations import ConversationStore
from maxd.store.runs import RunStore
from maxd.vault.store import VaultStore
from support.fake_vault_helper import FakeVaultHelper
from support.gates import FullAutoGate

_SECRET = "s3cret-value-123"


class _FailingSession:
    """A session whose snapshot read always fails, as a dead renderer would."""

    async def approved_snapshot(self, run_id: str, approved: object) -> None:
        raise BrowserDriverError("the tab is gone")


class _FailingView:
    """A view with no page: the lazy browser has not started yet."""

    def token(self) -> ViewToken:
        return ViewToken(0, 0)

    def changed_since(self, token: ViewToken) -> bool:
        return self.token() != token

    async def current_url(self) -> str:
        raise BrowserDriverError("the tab is gone")

    async def served_locally(self, url: str) -> bool:
        raise BrowserDriverError("the tab is gone")


class _FailingBrowser:
    """Just enough of BrowserService for gated_read plus the snapshot."""

    engine_ports: tuple[int, ...] = ()

    @asynccontextmanager
    async def actions(self, run_id: str):  # type: ignore[no-untyped-def] # test double: untyped context manager
        yield

    def view(self, run_id: str, redact: object) -> _FailingView:
        return _FailingView()

    async def session(self) -> _FailingSession:
        return _FailingSession()


def test_a_screenshot_is_refused_when_the_mask_cannot_be_built(tmp_path: Path) -> None:
    """No fresh snapshot, no mask, no screenshot: fail closed."""

    async def run() -> None:
        run_context = RunContext(
            "run-1", "full_auto", None, "fixture-chat", ConversationTaint(False)
        )
        run_context.activity.add_secret(_SECRET)
        files = BrowserFileTools(
            cast(BrowserService, _FailingBrowser()),
            FullAutoGate(),
            UploadFiles.on_this_mac(tmp_path, tmp_path / "data"),
        )
        shot = await files.screenshot(run_context, {})
        assert shot.is_error
        assert "mask" in shot.text
        assert shot.images == ()

    asyncio.run(run())


class _FillView:
    """One tab the fill and the screenshot tools share; its URL can move."""

    run_id = "run-1"
    track_replay = False

    def __init__(self, url: str) -> None:
        self.url = url

    async def probe_checks(self) -> Reading:
        return Reading(viewport={}, checks=())

    async def check(self, timeout_s: float, authorized: object, live: object) -> CheckOutcome:
        return CheckOutcome(
            result="passed",
            kind="human_check",
            role="checkbox",
            box=None,
            text="",
            seconds=0.1,
            crop=b"crop-bytes",
        )

    def token(self) -> ViewToken:
        return ViewToken(0, 0)

    def changed_since(self, token: ViewToken) -> bool:
        return self.token() != token

    async def current_url(self) -> str:
        return self.url

    async def served_locally(self, url: str) -> bool:
        return False

    def issued_ref(self, ref: str) -> ElementRef | None:
        return ElementRef("textbox", "Password") if ref == "e5" else None

    def issued_url(self) -> str:
        return self.url

    async def screenshot(self, element: object, approved: object) -> Screenshot:
        return Screenshot(b"png", Path("screenshot-1.png"))

    async def screenshot_masked(self, refs: object, approved: object) -> Screenshot:
        return Screenshot(b"masked", Path("screenshot-2.png"))


class _FillSession:
    def __init__(self, view: _FillView) -> None:
        self._view = view

    async def current_url(self, run_id: str) -> str:
        return self._view.url

    async def approved_snapshot(self, run_id: str, approved: object) -> SimpleNamespace:
        # A public server, as ``served_locally`` says: an unknown one counts as local.
        return SimpleNamespace(
            url=self._view.url, served_from="93.184.216.34", secret_refs=frozenset({"e5"})
        )


class _FillBrowser:
    """Just enough of BrowserService for the fill and screenshot tools."""

    engine_ports: tuple[int, ...] = ()

    def __init__(self, view: _FillView) -> None:
        self._view = view
        self._session = _FillSession(view)
        self._lock = asyncio.Lock()

    def has_tab(self, run_id: str) -> bool:
        return True

    def hold_for_owner(self, run_id: str) -> None:
        pass

    def release_hold(self, run_id: str) -> None:
        pass

    def actions(self, run_id: str) -> asyncio.Lock:
        return self._lock

    def view(self, run_id: str, redact: object) -> _FillView:
        return self._view

    async def session(self) -> _FillSession:
        return self._session

    async def fill_secret(
        self,
        run_id: str,
        ref: str,
        expected: ElementRef,
        host: str,
        secret: str,
        expected_url: str,
        live: Callable[[], bool],
        field_tokens: frozenset[str] | None = None,
        allow_processor_frame: bool = False,
        approved_frame_host: str | None = None,
        approved_amount: str | None = None,
    ) -> FillSecretResult:
        return FillSecretResult(True, None, len(secret))


def test_a_screenshot_on_the_filled_host_is_refused_for_the_run(tmp_path: Path) -> None:
    """Task 359, decided by t3: after a fill on a host, a screenshot on
    that host is refused for the rest of the run — the page may show the
    filled value and masking cannot prove it does not. Another host is
    unaffected (its screenshot still masks), and the owner can take
    control and look."""

    async def run() -> None:
        database_path = tmp_path / "vault.db"
        initialize_database(database_path)
        store = VaultStore(database_path, FakeVaultHelper(protocol_version=1))
        entry = await store.create(
            kind="password",
            label="Shop login",
            blob='{"password": "s3cret-value-123"}',
            host="shop.example",
            username_hint="ada",
            card_brand=None,
            card_last4=None,
            source="owner",
            now="2026-12-12T04:30:00+00:00",
        )
        runs = RunStore(database_path)
        conversation = ConversationStore(database_path).create_conversation(None)
        run_id = runs.create_run(conversation.id).id
        view = _FillView("https://shop.example/login")
        browser = cast(BrowserService, _FillBrowser(view))
        vault = VaultTools(store, browser, runs, FullAutoGate())
        files = BrowserFileTools(
            browser, FullAutoGate(), UploadFiles.on_this_mac(tmp_path, tmp_path / "data")
        )
        run_context = RunContext(
            run_id, "full_auto", None, "fixture-chat", ConversationTaint(False)
        )
        filled = await vault.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert not filled.is_error, filled.text

        shot = await files.screenshot(run_context, {})
        assert shot.is_error
        assert "may show the filled value" in shot.text
        assert "take control" in shot.text
        assert shot.images == ()
        element = await files.screenshot(run_context, {"ref": "e5"})
        assert element.is_error
        assert "may show the filled value" in element.text

        view.url = "https://other.example/"
        other = await files.screenshot(run_context, {})
        assert not other.is_error, other.text
        assert len(other.images) == 1

    asyncio.run(run())


def test_browser_check_crop_is_dropped_on_the_filled_host(tmp_path: Path) -> None:
    """Security review of #516: the filled-host refusal covered
    browser_screenshot only; browser_check still returned an unmasked
    crop of the page that may echo the filled value. The crop is
    dropped on that host; another host keeps it."""

    async def run() -> None:
        database_path = tmp_path / "vault.db"
        initialize_database(database_path)
        store = VaultStore(database_path, FakeVaultHelper(protocol_version=1))
        entry = await store.create(
            kind="password",
            label="Shop login",
            blob='{"password": "s3cret-value-123"}',
            host="shop.example",
            username_hint="ada",
            card_brand=None,
            card_last4=None,
            source="owner",
            now="2026-12-12T04:30:00+00:00",
        )
        runs = RunStore(database_path)
        conversation = ConversationStore(database_path).create_conversation(None)
        run_id = runs.create_run(conversation.id).id
        view = _FillView("https://shop.example/login")
        browser = cast(BrowserService, _FillBrowser(view))
        vault = VaultTools(store, browser, runs, FullAutoGate())
        tools = BrowserTools(browser, FullAutoGate())
        run_context = RunContext(
            run_id, "full_auto", None, "fixture-chat", ConversationTaint(False)
        )
        filled = await vault.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
        assert not filled.is_error, filled.text

        checked = await tools.check(run_context, {"timeout_s": 5})
        assert checked.images == ()
        assert "may show the filled value" in checked.text

        view.url = "https://other.example/"
        other = await tools.check(run_context, {"timeout_s": 5})
        assert len(other.images) == 1

    asyncio.run(run())


# A 64-character label: Chrome's URL parser accepts it, Python's IDNA
# codec rejects it, so a lookup through the codec found no host.
_LONG_HOST = f"{'a' * 64}.shop.example"


async def _fill_on(tmp_path: Path, url: str, host: str) -> tuple[RunContext, _FillBrowser]:
    """A run that filled a saved password on ``host`` at ``url``."""
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    store = VaultStore(database_path, FakeVaultHelper(protocol_version=1))
    entry = await store.create(
        kind="password",
        label="Shop login",
        blob='{"password": "s3cret-value-123"}',
        host=host,
        username_hint="ada",
        card_brand=None,
        card_last4=None,
        source="owner",
        now="2026-12-12T04:30:00+00:00",
    )
    runs = RunStore(database_path)
    run_id = runs.create_run(ConversationStore(database_path).create_conversation(None).id).id
    browser = _FillBrowser(_FillView(url))
    vault = VaultTools(store, cast(BrowserService, browser), runs, FullAutoGate())
    run_context = RunContext(run_id, "full_auto", None, "fixture-chat", ConversationTaint(False))
    filled = await vault.fill_secret(run_context, {"ref": entry.id, "field": "e5"})
    assert not filled.is_error, filled.text
    return run_context, browser


def test_a_host_the_idna_codec_rejects_still_refuses_screenshots(tmp_path: Path) -> None:
    """review-516-r2: the screenshot and browser_check host went through
    the IDNA codec, which returns no host for a label over 63
    characters, while the fill recorded the URL's own hostname; the
    hosts never matched and the unmasked crop was returned."""

    async def run() -> None:
        url = f"https://{_LONG_HOST}/login"
        run_context, browser = await _fill_on(tmp_path, url, _LONG_HOST)
        service = cast(BrowserService, browser)
        files = BrowserFileTools(
            service, FullAutoGate(), UploadFiles.on_this_mac(tmp_path, tmp_path / "data")
        )
        shot = await files.screenshot(run_context, {})
        assert shot.is_error
        assert shot.images == ()
        checked = await BrowserTools(service, FullAutoGate()).check(run_context, {"timeout_s": 5})
        assert checked.images == ()
        assert "may show the filled value" in checked.text

    asyncio.run(run())
