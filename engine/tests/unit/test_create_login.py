"""A made login: its password, its vault row, its fills and its refusals (task 634)."""

import asyncio
import functools
import json
from collections.abc import Callable, Coroutine
from types import SimpleNamespace
from typing import Any, cast

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser_login import LOGIN_REFUSALS, BrowserLoginTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_categories import always_asks, tool_category
from maxd.browser.driver.types import ElementRef
from maxd.vault.errors import VaultEntryMissingError
from maxd.vault.passwords import new_password
from maxd.vault.store import VaultEntry, build_entry

URL = "https://shop.example/signup"


def _async(test: Callable[[], Coroutine[Any, Any, None]]) -> Callable[[], None]:
    """Run an async test in its own loop, as the engine's other async tests do."""

    @functools.wraps(test)
    def run() -> None:
        asyncio.run(test())

    return run


PASSWORD = ElementRef("textbox", "Password")
REPEAT = ElementRef("textbox", "Repeat password")


class FakeActivity:
    def __init__(self) -> None:
        self.secrets: list[str] = []
        self.hosts: list[str] = []

    def add_secret(self, secret: str) -> None:
        self.secrets.append(secret)

    def add_filled_host(self, host: str) -> None:
        self.hosts.append(host)

    def redact(self, text: str) -> str:
        return text


class FakeView:
    def issued_ref(self, ref: str) -> ElementRef | None:
        return {"p1": PASSWORD, "p2": REPEAT}.get(ref)


class FakeSession:
    def __init__(self, url: str) -> None:
        self.url = url

    async def current_url(self, run_id: str) -> str:
        return self.url


class FakeBrowser:
    def __init__(self, url: str = URL) -> None:
        self.url = url
        self.fills: list[tuple[str, str]] = []
        self.fail_on: str | None = None

    def view(self, run_id: str, redact: object) -> FakeView:
        return FakeView()

    async def session(self) -> FakeSession:
        return FakeSession(self.url)

    async def fill_secret(
        self,
        run_id: str,
        ref: str,
        expected: ElementRef,
        host: str,
        secret: str,
        expected_url: str,
        live: object,
    ) -> object:
        if self.fail_on == ref and secret:
            return SimpleNamespace(ok=False, code="fill_mismatch", length=None)
        self.fills.append((ref, secret))
        return SimpleNamespace(ok=True, code=None, length=len(secret))


class FakeGate:
    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
        self.asked: list[tuple[str, ToolTarget]] = []

    async def check(self, run: object, tool: str, target: ToolTarget) -> GateDecision:
        self.asked.append((tool, target))
        return GateDecision(self.allowed, "" if self.allowed else "Blocked", live=lambda: True)

    def asks_for_risk(self, run: object, tool: str, target: ToolTarget) -> bool:
        return False


class FakeStore:
    """The store's stage, commit and discard, without SQLite.

    The unique login index and the swap are tested on the real store in
    ``test_create_login_vault``.
    """

    def __init__(self, entries: list[VaultEntry] | None = None, fail: bool = False) -> None:
        self.entries = entries or []
        self.fail = fail
        self.deleted: list[str] = []
        self.discarded: list[str] = []

    async def list_entries(self) -> list[VaultEntry]:
        return self.entries

    async def stage(self, **values: object) -> VaultEntry:
        if self.fail:
            raise VaultEntryMissingError("the Keychain refused")
        return build_entry(
            kind="password",
            label=cast(str, values["label"]),
            host=cast(str, values["host"]),
            username_hint=cast(str, values["username_hint"]),
            card_brand=None,
            card_last4=None,
            source="chrome",
            now="2026-12-15T00:00:00Z",
        )

    async def commit(self, entry: VaultEntry, replacing: VaultEntry | None = None) -> None:
        if replacing is not None:
            self.entries.remove(replacing)
            self.deleted.append(replacing.id)
        self.entries.append(entry)

    async def discard(self, entry: VaultEntry) -> None:
        self.discarded.append(entry.id)


class FakeRuns:
    def __init__(self) -> None:
        self.events: list[object] = []

    def append_event(self, run_id: str, event: object) -> None:
        self.events.append(event)


def _login_entry(host: str = "shop.example", username: str = "ada@example.com") -> VaultEntry:
    return build_entry(
        kind="password",
        label=host,
        host=host,
        username_hint=username,
        card_brand=None,
        card_last4=None,
        source="chrome",
        now="2026-12-14T00:00:00Z",
    )


def _run(activity: FakeActivity | None = None) -> RunContext:
    return cast(
        RunContext,
        SimpleNamespace(run_id="run-1", activity=activity or FakeActivity()),
    )


def _tools(
    browser: FakeBrowser | None = None,
    gate: FakeGate | None = None,
    store: FakeStore | None = None,
    runs: FakeRuns | None = None,
) -> BrowserLoginTools:
    return BrowserLoginTools(
        cast(object, browser or FakeBrowser()),  # type: ignore[arg-type]
        cast(object, gate or FakeGate()),  # type: ignore[arg-type]
        cast(object, store or FakeStore()),  # type: ignore[arg-type]
        cast(object, runs or FakeRuns()),  # type: ignore[arg-type]
    )


def test_a_made_password_holds_every_class_and_reads_clean() -> None:
    made = {new_password() for _ in range(200)}
    assert len(made) == 200
    for password in made:
        assert len(password) == 20
        assert any(char.islower() for char in password)
        assert any(char.isupper() for char in password)
        assert any(char.isdigit() for char in password)
        assert any(not char.isalnum() for char in password)
        assert not set(password) & set("l1O0I")


def test_a_made_login_always_asks() -> None:
    target = ToolTarget(URL, "create_login")
    assert always_asks("browser_create_login", target)
    assert tool_category("browser_create_login", False) == "web_browsing"
    assert tool_category("safari_act", False) == "web_browsing"
    assert tool_category("safari_read", False) == "web_browsing"


@_async
async def test_a_login_is_made_filled_and_kept_without_its_password() -> None:
    browser, gate, store, runs = FakeBrowser(), FakeGate(), FakeStore(), FakeRuns()
    activity = FakeActivity()
    tools = _tools(browser, gate, store, runs)
    result = await tools.create(
        _run(activity),
        {"username": "ada@example.com", "password_field": "p1", "repeat_field": "p2"},
    )
    assert not result.is_error, result.text
    body = json.loads(result.text)
    assert body == {
        "created": True,
        "host": "shop.example",
        "username": "ada@example.com",
        "fields_filled": 2,
    }
    secret = browser.fills[0][1]
    assert secret not in result.text
    assert [ref for ref, _ in browser.fills] == ["p1", "p2"]
    assert activity.secrets == [secret] and activity.hosts == ["shop.example"]
    assert len(store.entries) == 1 and store.entries[0].username_hint == "ada@example.com"
    assert gate.asked[0][0] == "browser_create_login"
    assert gate.asked[0][1].fill_username == "ada@example.com"
    # The trail records the login and its length, never the value.
    event = cast(SimpleNamespace, runs.events[0])
    assert event.length == 20 and event.kind == "password"


@_async
async def test_an_existing_login_is_refused_unless_replaced() -> None:
    old = _login_entry()
    store = FakeStore([old])
    gate = FakeGate()
    tools = _tools(gate=gate, store=store)
    result = await tools.create(_run(), {"username": "ADA@example.com", "password_field": "p1"})
    assert result.is_error and result.text == LOGIN_REFUSALS["duplicate"]
    assert gate.asked == []

    replaced = await tools.create(
        _run(), {"username": "ada@example.com", "password_field": "p1", "replace": True}
    )
    assert not replaced.is_error, replaced.text
    assert store.deleted == [old.id]


@_async
async def test_an_unavailable_vault_refuses_before_the_page() -> None:
    browser, store = FakeBrowser(), FakeStore(fail=True)
    tools = _tools(browser=browser, store=store)
    result = await tools.create(_run(), {"username": "ada@example.com", "password_field": "p1"})
    assert result.is_error and result.text == LOGIN_REFUSALS["vault_unavailable"]
    assert browser.fills == []


@_async
async def test_a_page_that_is_not_https_refuses() -> None:
    browser = FakeBrowser("http://shop.example/signup")
    tools = _tools(browser=browser)
    result = await tools.create(_run(), {"username": "ada@example.com", "password_field": "p1"})
    assert result.is_error and result.text == LOGIN_REFUSALS["not_https"]
    assert browser.fills == []


@_async
async def test_a_port_other_than_443_refuses() -> None:
    browser = FakeBrowser("https://shop.example:8443/signup")
    tools = _tools(browser=browser)
    result = await tools.create(_run(), {"username": "ada@example.com", "password_field": "p1"})
    assert result.is_error and result.text == LOGIN_REFUSALS["bad_port"]


@_async
async def test_a_refused_gate_keeps_the_vault_untouched() -> None:
    browser, store = FakeBrowser(), FakeStore()
    tools = _tools(browser=browser, gate=FakeGate(allowed=False), store=store)
    result = await tools.create(_run(), {"username": "ada@example.com", "password_field": "p1"})
    assert result.is_error and "Blocked" in result.text
    assert store.entries == [] and browser.fills == []


@_async
async def test_a_fill_that_fails_takes_the_login_back() -> None:
    browser, store = FakeBrowser(), FakeStore()
    browser.fail_on = "p1"
    tools = _tools(browser=browser, store=store)
    result = await tools.create(_run(), {"username": "ada@example.com", "password_field": "p1"})
    assert result.is_error and result.text == LOGIN_REFUSALS["fill_mismatch"]
    assert browser.fills == []
    assert store.entries == [] and len(store.discarded) == 1


@_async
async def test_a_failed_repeat_fill_empties_the_password_field() -> None:
    """Review of task 634 (finding 4): the password field filled, the repeat
    field failed, and the login was removed while the first field still held
    the made password, which the page could send. It is emptied first."""
    browser, store = FakeBrowser(), FakeStore()
    browser.fail_on = "p2"
    tools = _tools(browser=browser, store=store)
    result = await tools.create(
        _run(), {"username": "ada@example.com", "password_field": "p1", "repeat_field": "p2"}
    )
    assert result.is_error and result.text == LOGIN_REFUSALS["fill_mismatch"]
    secret = browser.fills[0][1]
    assert browser.fills == [("p1", secret), ("p1", "")]
    assert store.entries == [] and len(store.discarded) == 1
