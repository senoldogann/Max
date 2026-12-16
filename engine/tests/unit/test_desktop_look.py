"""desktop_look presentations through the tool: skeleton, expand, diff."""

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

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))


class DenseDriver:
    """A mail-like dense window: a sidebar region and a long message table."""

    def __init__(self) -> None:
        self.applied: list[str] = []
        self.window_key_value = 514
        self.status = "Inbox"
        self.first_message = "Sender 0"
        self.front = "test.editor"
        self.truncated = False
        self.flat = False
        self.refresh_enabled = True
        self.refresh_secure = False

    def identify(self, app: str | None) -> str:
        return self.front

    def window_key(self, app: str | None) -> int | None:
        return self.window_key_value

    def resolve_open(self, app: str) -> ResolvedApp:
        return ResolvedApp(app, app)

    def focus(self, app: str) -> str:
        self.applied.append("focus")
        return app

    def open(self, app: str, live: Callable[[], bool]) -> str:
        self.applied.append("open")
        return app

    def restore_focus(self) -> str | None:
        self.applied.append("restore_focus")
        return None

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no menu or key_combo step in this test")

    def read(self, app: str | None) -> Snapshot:
        sidebar = AxNode(
            "AXOutline",
            501,
            title="Mailboxes",
            children=(
                AxNode(
                    "AXRow",
                    600,
                    children=(AxNode("AXStaticText", 601, value=self.status),),
                ),
                AxNode(
                    "AXRow",
                    602,
                    children=(
                        AxNode(
                            "AXTextField" if self.refresh_secure else "AXButton",
                            603,
                            subrole="AXSecureTextField" if self.refresh_secure else "",
                            title="Refresh",
                            enabled=self.refresh_enabled,
                        ),
                    ),
                ),
            ),
        )
        rows = tuple(
            AxNode(
                "AXRow",
                1000 + index * 10,
                children=(
                    AxNode(
                        "AXCell",
                        1001 + index * 10,
                        children=(
                            AxNode(
                                "AXStaticText",
                                1002 + index * 10,
                                value=self.first_message if index == 0 else f"Sender {index}",
                            ),
                        ),
                    ),
                    AxNode(
                        "AXCell",
                        1003 + index * 10,
                        children=(
                            AxNode(
                                "AXStaticText",
                                1004 + index * 10,
                                value=f"Subject of message number {index}",
                            ),
                        ),
                    ),
                    AxNode(
                        "AXCell",
                        1005 + index * 10,
                        children=(
                            AxNode(
                                "AXStaticText",
                                1006 + index * 10,
                                value="The first line of the message body.",
                            ),
                        ),
                    ),
                ),
            )
            for index in range(60)
        )
        toolbar = AxNode(
            "AXToolbar",
            504,
            children=tuple(
                AxNode("AXButton", 700 + index, title=name)
                for index, name in enumerate(("Get Mail", "Compose", "Reply"))
            ),
        )
        root = AxNode(
            "AXWindow",
            self.window_key_value,
            title="Inbox - Mail",
            children=(
                toolbar,
                AxNode(
                    "AXSplitGroup",
                    515,
                    children=(sidebar, AxNode("AXTable", 513, title="Messages", children=rows)),
                ),
            ),
        )
        if self.flat:
            root = AxNode(
                "AXWindow",
                self.window_key_value,
                title="Flat",
                children=tuple(
                    AxNode(
                        "AXButton",
                        100 + index,
                        title=(
                            "# dense window (fake)"
                            if index == 0
                            else f"Flat action number {index} with a long name"
                        ),
                    )
                    for index in range(400)
                ),
            )
        return Snapshot(self.front, 2, root, self.truncated)

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        return PreparedControl(
            ActionIdentity("test.editor", "AXButton", "Refresh", ()),
            lambda: self.applied.append(step.action),
        )


def _region_ref(text: str, label: str) -> str:
    line = next(line for line in text.splitlines() if f'"{label}"' in line)
    return line.split("]")[0].strip(" [")


def test_a_dense_look_returns_a_skeleton_that_expands_to_actable_refs() -> None:
    async def scenario() -> None:
        driver = DenseDriver()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            looked = await tools.call(_RUN, "desktop_look", {})
            assert not looked.is_error
            assert "# dense window" in looked.text
            assert "Sender 42" not in looked.text
            expanded = await tools.call(
                _RUN, "desktop_look", {"expand": _region_ref(looked.text, "Mailboxes")}
            )
            assert not expanded.is_error
            assert "# expanded region" in expanded.text
            assert '"Inbox"' in expanded.text
            acted = await tools.call(
                _RUN,
                "desktop_act",
                {"steps": [{"action": "click", "ref": _region_ref(expanded.text, "Refresh")}]},
            )
            assert not acted.is_error
            assert driver.applied[:1] == ["click"]
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_repeat_look_in_the_same_run_returns_a_diff() -> None:
    async def scenario() -> None:
        driver = DenseDriver()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            driver.status = "Inbox (3)"
            looked = await tools.call(_RUN, "desktop_look", {})
            assert not looked.is_error
            assert "# changed since your previous look" in looked.text
            assert '"Inbox (3)"' in looked.text
            assert "Sender 42" not in looked.text
            # A different run never diffs against a view it never saw.
            other = RunContext(
                "other-run", "full_auto", None, "fixture-chat", ConversationTaint(False)
            )
            fresh = await tools.call(other, "desktop_look", {})
            assert "# dense window" in fresh.text
            # Nor does the same run at a different window of the same app.
            driver.window_key_value = 999
            moved = await tools.call(_RUN, "desktop_look", {})
            assert "# dense window" in moved.text
        finally:
            await service.close()

    asyncio.run(scenario())


def test_expand_is_refused_without_a_skeleton_from_the_same_run() -> None:
    async def scenario() -> None:
        driver = DenseDriver()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            # No look yet in this run.
            refused = await tools.call(_RUN, "desktop_look", {"expand": "a1"})
            assert refused.is_error
            looked = await tools.call(_RUN, "desktop_look", {})
            region = _region_ref(looked.text, "Messages")
            # Another run cannot expand this run's skeleton.
            other = RunContext(
                "other-run", "full_auto", None, "fixture-chat", ConversationTaint(False)
            )
            refused = await tools.call(other, "desktop_look", {"expand": region})
            assert refused.is_error
            # A ref that is not a shown region cannot be expanded.
            refused = await tools.call(_RUN, "desktop_look", {"expand": "a9999"})
            assert refused.is_error
            assert "region reference" in refused.text
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_ref_can_only_be_used_by_the_run_it_was_issued_to() -> None:
    """Task 353, from the #319 review: DesktopService is shared by all runs,
    so run B could act on a ref only run A was shown, as long as A looked
    last. B is refused until it looks itself."""

    async def scenario() -> None:
        driver = DenseDriver()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            other = RunContext(
                "other-run", "full_auto", None, "fixture-chat", ConversationTaint(False)
            )
            looked = await tools.call(_RUN, "desktop_look", {})
            expanded = await tools.call(
                _RUN, "desktop_look", {"expand": _region_ref(looked.text, "Mailboxes")}
            )
            refresh = _region_ref(expanded.text, "Refresh")
            refused = await tools.call(
                other, "desktop_act", {"steps": [{"action": "click", "ref": refresh}]}
            )
            assert refused.is_error
            assert "Look again and use a reference from the latest desktop view." in refused.text
            assert driver.applied == []
            # After its own look, the other run can act on the ref it was shown.
            looked = await tools.call(other, "desktop_look", {})
            expanded = await tools.call(
                other, "desktop_look", {"expand": _region_ref(looked.text, "Mailboxes")}
            )
            acted = await tools.call(
                other,
                "desktop_act",
                {"steps": [{"action": "click", "ref": _region_ref(expanded.text, "Refresh")}]},
            )
            assert not acted.is_error
            assert driver.applied[:1] == ["click"]
        finally:
            await service.close()

    asyncio.run(scenario())
