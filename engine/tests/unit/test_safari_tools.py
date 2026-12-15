"""The Safari tools: the gate, the secret-field rule and the view (task 634)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from types import SimpleNamespace
from typing import Any, cast

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.safari import (
    SECRET_FIELD_REFUSAL,
    SafariTools,
    is_secret_mark,
    render_view,
)
from maxd.safari.desk import SafariError
from maxd.safari.types import PageElement, PageRead, PlaceReply, StepAnswer, TabPin


def _async(test: Callable[[], Coroutine[Any, Any, None]]) -> Callable[[], None]:
    """Run an async test in its own loop, as the engine's other async tests do."""

    @functools.wraps(test)
    def run() -> None:
        asyncio.run(test())

    return run


PAGE = PageRead(
    url="https://a.example/form",
    title="A form",
    ready="complete",
    elements=(
        PageElement(ref="s1", role="textbox", name="Email", tag="input", mark=""),
        PageElement(ref="s2", role="textbox", name="Password", tag="input", mark="password"),
        PageElement(ref="s3", role="button", name="Create account", tag="button", mark=""),
    ),
    more=0,
    text="Sign up",
    text_chars=7,
)


class FakeGate:
    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
        self.asked: list[tuple[str, ToolTarget]] = []

    async def check(self, run: object, tool: str, target: ToolTarget) -> GateDecision:
        self.asked.append((tool, target))
        return GateDecision(self.allowed, "" if self.allowed else "Blocked", live=lambda: True)

    def asks_for_risk(self, run: object, tool: str, target: ToolTarget) -> bool:
        return False


class FakeDesk:
    def __init__(self, page: PageRead = PAGE) -> None:
        self.page = page
        self.opened: list[str] = []
        self.steps: list[dict[str, object]] = []

    def last_read(self, run_id: str) -> PageRead | None:
        return self.page

    async def front(self, run_id: str) -> TabPin:
        return TabPin(window=1, tab=1, url=self.page.url)

    async def open(self, run_id: str, url: str, rule: object) -> TabPin:
        self.opened.append(url)
        return TabPin(window=1, tab=2, url=url, opened=True)

    async def read(self, run_id: str, limit: int, text_chars: int, rule: object) -> PageRead:
        return self.page

    async def step(self, run_id: str, command: dict[str, object], rule: object) -> StepAnswer:
        self.steps.append(command)
        return StepAnswer(done=True, detail="clicked", verified=None)

    async def settle(self, run_id: str, text_chars: int, rule: object) -> PlaceReply:
        return PlaceReply(ok=True, url=self.page.url, ready="complete", text="Settled")


def _run() -> RunContext:
    return cast(RunContext, SimpleNamespace(run_id="run-1"))


def test_a_secret_mark_is_recognized() -> None:
    assert is_secret_mark("password")
    assert is_secret_mark("section-blue new-password")
    assert is_secret_mark("one-time-code")
    assert not is_secret_mark("")
    assert not is_secret_mark("username")


def test_the_view_lists_elements_with_refs_and_text() -> None:
    text = render_view(PAGE)
    assert 's1 textbox "Email"' in text
    assert 's3 button "Create account"' in text
    assert text.endswith("Sign up")


@_async
async def test_read_goes_through_the_gate_as_a_read() -> None:
    gate = FakeGate()
    tools = SafariTools(cast(object, FakeDesk()), cast(object, gate))  # type: ignore[arg-type]
    result = await tools.read(_run(), {})
    assert not result.is_error
    assert gate.asked == [("safari_read", gate.asked[0][1])]
    assert gate.asked[0][1].url == PAGE.url
    assert gate.asked[0][1].action == "read"


@_async
async def test_a_refused_read_returns_the_gate_words() -> None:
    gate = FakeGate(allowed=False)
    tools = SafariTools(cast(object, FakeDesk()), cast(object, gate))  # type: ignore[arg-type]
    result = await tools.read(_run(), {})
    assert result.is_error and "Blocked" in result.text


@_async
async def test_act_asks_for_every_step() -> None:
    gate = FakeGate()
    desk = FakeDesk()
    tools = SafariTools(cast(object, desk), cast(object, gate))  # type: ignore[arg-type]
    result = await tools.act(
        _run(),
        {"steps": [{"action": "fill", "ref": "s1", "text": "a@example.com"}]},
    )
    assert not result.is_error
    assert gate.asked[0][0] == "safari_act"
    assert gate.asked[0][1].action == "fill"
    assert gate.asked[0][1].role == "textbox"
    assert desk.steps == [{"action": "fill", "ref": "s1", "name": "Email", "text": "a@example.com"}]


@_async
async def test_a_password_field_is_never_typed_into() -> None:
    gate = FakeGate()
    desk = FakeDesk()
    tools = SafariTools(cast(object, desk), cast(object, gate))  # type: ignore[arg-type]
    result = await tools.act(
        _run(), {"steps": [{"action": "fill", "ref": "s2", "text": "hunter2"}]}
    )
    assert result.is_error
    assert result.text == SECRET_FIELD_REFUSAL
    assert gate.asked == [] and desk.steps == []


@_async
async def test_a_step_with_an_unknown_ref_is_refused() -> None:
    tools = SafariTools(cast(object, FakeDesk()), cast(object, FakeGate()))  # type: ignore[arg-type]
    result = await tools.act(_run(), {"steps": [{"action": "click", "ref": "s99"}]})
    assert result.is_error and "Read the Safari tab again" in result.text


@_async
async def test_a_press_without_a_key_is_refused() -> None:
    tools = SafariTools(FakeDesk(), cast(object, FakeGate()))  # type: ignore[arg-type]
    result = await tools.act(_run(), {"steps": [{"action": "press"}]})
    assert result.is_error and "key" in result.text


@_async
async def test_open_refuses_max_own_engine_page() -> None:
    desk = FakeDesk()
    tools = SafariTools(desk, FakeGate(), frozenset({8787}))  # type: ignore[arg-type]
    result = await tools.open(_run(), {"url": "http://127.0.0.1:8787/"})
    assert result.is_error and "engine" in result.text
    assert desk.opened == []


@_async
async def test_open_refuses_a_url_with_credentials() -> None:
    desk = FakeDesk()
    tools = SafariTools(desk, FakeGate())  # type: ignore[arg-type]
    result = await tools.open(_run(), {"url": "https://user:pass@example.com/"})
    assert result.is_error
    assert desk.opened == []


@_async
async def test_open_reports_a_safari_failure_in_words() -> None:
    class Broken(FakeDesk):
        async def open(self, run_id: str, url: str, rule: object) -> TabPin:
            raise SafariError("Safari is not running: open a page with safari_open first.", "no")

    tools = SafariTools(Broken(), FakeGate())  # type: ignore[arg-type]
    result = await tools.open(_run(), {"url": "https://a.example/"})
    assert result.is_error and "Safari is not running" in result.text


def test_the_view_never_shows_a_secret_or_card_value() -> None:
    """Review of task 634 (finding 1, probe test_safari_read_shows_password_value):
    render_view printed value='…' for a password field, so a page that sends a
    value anyway still reached the model. The view is the second guard."""
    page = PAGE.model_copy(
        update={
            "elements": (
                PageElement(
                    ref="s1",
                    role="textbox",
                    name="Password",
                    tag="input",
                    mark="password",
                    value="Owner$Secret9",
                ),
                PageElement(
                    ref="s2",
                    role="textbox",
                    name="Card",
                    tag="input",
                    mark="billing cc-number",
                    value="4111111111111111",
                ),
                PageElement(
                    ref="s3", role="textbox", name="Code", tag="input", mark="one-time-code"
                ),
                PageElement(
                    ref="s4", role="textbox", name="Name", tag="input", mark="", value="Ada"
                ),
            )
        }
    )
    view = render_view(page)
    assert "Owner$Secret9" not in view and "4111111111111111" not in view
    assert 's1 textbox "Password" (filled)' in view
    assert 's2 textbox "Card" (filled)' in view
    assert 's3 textbox "Code"\n' in view
    assert "s4 textbox \"Name\" value='Ada'" in view


@_async
async def test_a_read_that_lands_on_another_page_is_gated_on_it() -> None:
    """Review of task 634 (finding 3): safari_read gated the pinned address,
    then returned the page the tab showed by then. The page read is gated too."""

    class Moved(FakeDesk):
        async def front(self, run_id: str) -> TabPin:
            return TabPin(window=1, tab=1, url="https://a.example/start")

    gate = FakeGate()
    tools = SafariTools(cast(object, Moved()), cast(object, gate))  # type: ignore[arg-type]
    result = await tools.read(_run(), {})
    assert not result.is_error
    assert [target.url for _, target in gate.asked] == ["https://a.example/start", PAGE.url]

    class BlocksTheLandedPage(FakeGate):
        async def check(self, run: object, tool: str, target: ToolTarget) -> GateDecision:
            self.allowed = target.url != PAGE.url
            return await super().check(run, tool, target)

    blocking = BlocksTheLandedPage()
    tools = SafariTools(cast(object, Moved()), cast(object, blocking))  # type: ignore[arg-type]
    refused = await tools.read(_run(), {})
    assert refused.is_error and "Blocked" in refused.text and "Sign up" not in refused.text
