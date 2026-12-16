"""A filled secret is redacted from a desktop look before the line clips the value.

Found by fix-354-r2: ``desktop_look`` clipped an element's value at 80 characters before
the run's redaction ran on the result, so a filled secret longer than that no longer
matched and a plain (non-secure) field echoing it, such as a show-password field or an
error line, showed its prefix (task 639). The look, its diff and an expanded region all
present the same redacted view.
"""

import asyncio
from collections.abc import Callable
from time import monotonic

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopService, PreparedControl, ResolvedApp, Snapshot
from maxd.desktop.view import AxNode
from support.gates import FullAutoGate

#: Longer than 80 characters (and than the 140 a text line keeps), no part of it
#: ordinary screen text.
_SECRET = "Pw-" + "".join(chr(97 + (index * 7) % 26) for index in range(157))
_WINDOW = 514


class _Driver:
    """One window with a plain text field echoing ``shown``; ``dense`` adds a long table
    so the first look is a skeleton."""

    def __init__(self, shown: str, dense: bool = False) -> None:
        self.shown = shown
        self.dense = dense

    def identify(self, app: str | None) -> str:
        return "test.editor"

    def window_key(self, app: str | None) -> int | None:
        return _WINDOW

    def resolve_open(self, app: str) -> ResolvedApp:
        return ResolvedApp(app, app)

    def focus(self, app: str) -> str:
        return app

    def open(self, app: str, live: Callable[[], bool]) -> str:
        return app

    def restore_focus(self) -> str | None:
        return None

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no app step in this test")

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        return PreparedControl(ActionIdentity("test.editor", "AXButton", "", ()), lambda: None)

    def read(self, app: str | None) -> Snapshot:
        form = AxNode(
            "AXGroup",
            501,
            title="Sign in",
            children=(
                AxNode("AXTextField", 601, title="Password (shown)", value=self.shown),
                AxNode("AXStaticText", 602, value=f"Wrong password {self.shown}"),
            ),
        )
        # Enough unchanged controls that a repeat look prefers a diff.
        toolbar = AxNode(
            "AXToolbar",
            504,
            children=tuple(
                AxNode("AXButton", 700 + index, title=f"Tool {index}") for index in range(40)
            ),
        )
        children: tuple[AxNode, ...] = (form, toolbar)
        if self.dense:
            rows = tuple(
                AxNode(
                    "AXRow",
                    1000 + index * 10,
                    children=(
                        AxNode("AXStaticText", 1001 + index * 10, value=f"Row number {index}"),
                        AxNode("AXButton", 1002 + index * 10, title=f"Open row {index}"),
                    ),
                )
                for index in range(150)
            )
            children = (form, toolbar, AxNode("AXTable", 513, title="Rows", children=rows))
        return Snapshot(
            "test.editor", 2, AxNode("AXWindow", _WINDOW, title="Editor", children=children), False
        )


def _run() -> RunContext:
    run = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
    run.activity.add_secret(_SECRET)
    return run


def _assert_no_prefix(text: str) -> None:
    """Not even the first 12 characters of the secret show, and the redaction marker does."""
    assert _SECRET[:12] not in text
    assert "[redacted]" in text


def test_a_long_secret_in_a_plain_text_field_is_redacted_from_the_look() -> None:
    async def scenario() -> None:
        service = DesktopService(_Driver(_SECRET), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            looked = await tools.call(_run(), "desktop_look", {})
            assert not looked.is_error
            assert "textfield" in looked.text
            _assert_no_prefix(looked.text)
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_long_secret_that_appears_since_the_last_look_is_redacted_from_the_diff() -> None:
    async def scenario() -> None:
        driver = _Driver("")
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            run = _run()
            assert not (await tools.call(run, "desktop_look", {})).is_error
            driver.shown = _SECRET
            looked = await tools.call(run, "desktop_look", {})
            assert "# changed since your previous look" in looked.text
            _assert_no_prefix(looked.text)
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_long_secret_changed_past_the_clip_is_redacted_from_the_diff_note() -> None:
    """A change past the clip is said with the value's tail, which was a secret's suffix."""

    async def scenario() -> None:
        notes = "Notes: " + "n" * 90
        driver = _Driver(notes)
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            run = _run()
            assert not (await tools.call(run, "desktop_look", {})).is_error
            driver.shown = f"{notes} {_SECRET}"
            looked = await tools.call(run, "desktop_look", {})
            assert "(value changed: now" in looked.text
            assert _SECRET[-12:] not in looked.text
            _assert_no_prefix(looked.text)
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_long_secret_in_an_expanded_region_is_redacted() -> None:
    async def scenario() -> None:
        service = DesktopService(_Driver(_SECRET, dense=True), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            run = _run()
            looked = await tools.call(run, "desktop_look", {})
            assert "# dense window" in looked.text
            region = next(line for line in looked.text.splitlines() if '"Sign in"' in line)
            ref = region.split("]")[0].strip(" [")
            expanded = await tools.call(run, "desktop_look", {"expand": ref})
            assert "# expanded region" in expanded.text
            _assert_no_prefix(expanded.text)
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_look_without_a_filled_secret_still_shows_the_clipped_value() -> None:
    async def scenario() -> None:
        service = DesktopService(_Driver(_SECRET), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            run = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
            looked = await tools.call(run, "desktop_look", {})
            assert f"='{_SECRET[:77]}...'" in looked.text
        finally:
            await service.close()

    asyncio.run(scenario())
