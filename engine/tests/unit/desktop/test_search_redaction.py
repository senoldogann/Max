"""A filled secret is redacted from a desktop search before a hit line clips the value.

Found by fix-639: after task 354 added ``desktop_search``, its hits were rendered from the
view as read, so a hit line clipped a plain field's value at 80 characters (and a hit's
named ancestor at 60) before the run's redaction ran on the result. A filled secret
longer than that no longer matched and its prefix showed. The search now renders from
the same fully redacted view as the look.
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

#: 160 characters, longer than any clip, no part of it ordinary screen text.
_SECRET = "Pw-" + "".join(chr(97 + (index * 7) % 26) for index in range(157))
_WINDOW = 514


class _Driver:
    """One window with a plain text field echoing ``shown``, and a group named by it."""

    def __init__(self, shown: str) -> None:
        self.shown = shown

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
        named = AxNode(
            "AXGroup", 502, title=self.shown, children=(AxNode("AXButton", 603, title="Submit"),)
        )
        root = AxNode("AXWindow", _WINDOW, title="Editor", children=(form, named))
        return Snapshot("test.editor", 2, root, False)


def _search(run: RunContext, query: str) -> str:
    async def scenario() -> str:
        service = DesktopService(_Driver(_SECRET), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            found = await tools.call(run, "desktop_search", {"app": "Editor", "query": query})
            assert not found.is_error
            return found.text
        finally:
            await service.close()

    return asyncio.run(scenario())


def _secret_run() -> RunContext:
    run = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
    run.activity.add_secret(_SECRET)
    return run


def test_a_long_secret_in_a_matching_field_is_redacted_from_the_search() -> None:
    text = _search(_secret_run(), "password")
    assert "textfield" in text
    assert _SECRET[:12] not in text
    assert "[redacted]" in text


def test_a_long_secret_naming_a_hits_ancestor_is_redacted_from_the_search() -> None:
    text = _search(_secret_run(), "submit")
    assert "Submit" in text
    assert _SECRET[:12] not in text
    assert "[redacted]" in text


def test_a_search_without_a_filled_secret_still_shows_the_clipped_value() -> None:
    text = _search(
        RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
        "password",
    )
    assert f"='{_SECRET[:77]}...'" in text
