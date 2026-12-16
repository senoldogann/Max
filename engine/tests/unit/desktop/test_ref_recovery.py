"""Task 396: refuse an omitted, stale desktop ref, then reissue by printing."""

import asyncio
from time import monotonic
from typing import Literal

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.desktop.service import DesktopService, Snapshot
from maxd.desktop.view import AxNode
from support.gates import FullAutoGate
from unit.test_desktop_look import DenseDriver

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))


class _ListDriver(DenseDriver):
    def read(self, app: str | None) -> Snapshot:
        rows = tuple(
            AxNode(
                "AXRow",
                100 + 3 * index,
                children=(
                    AxNode(
                        "AXStaticText",
                        101 + 3 * index,
                        value=self.status if index == 0 else str(index),
                    ),
                    AxNode("AXButton", 102 + 3 * index, title=f"Action {index}"),
                ),
            )
            for index in range(20)
        )
        listing = AxNode("AXTable", 2, title="Items", children=rows)
        root = AxNode("AXWindow", self.window_key_value, title="Window", children=(listing,))
        return Snapshot(self.front, 2, root, False)


def _ref(text: str, label: str) -> str:
    line = next(line for line in text.splitlines() if f'"{label}"' in line)
    return line.split("]")[0].strip(" [")


@pytest.mark.parametrize("reason", ["changing", "refused", "unchanged"])
def test_a_withdrawn_ref_recovers_only_when_needed(
    reason: Literal["changing", "refused", "unchanged"],
) -> None:
    """Task 396: ongoing diffs stay small, recovery prints rather than silently reissuing."""

    async def verify() -> None:
        driver = _ListDriver()
        service = DesktopService(driver, monotonic)
        tools = DesktopTools(service, FullAutoGate(), None).registry()
        try:
            first = await tools.call(_RUN, "desktop_look", {})
            ref = _ref(first.text, "Action 10")
            driver.status = "One"
            diff = await tools.call(_RUN, "desktop_look", {})
            assert "# changed since" in diff.text
            assert f"[{ref}]" not in diff.text
            if reason == "refused":
                send = await tools.call(
                    _RUN, "desktop_act", {"steps": [{"action": "click", "ref": ref}]}
                )
                assert send.is_error and "Look again" in send.text
                assert "click" not in driver.applied
            if reason != "unchanged":
                driver.status = "Two"
            next_look = await tools.call(_RUN, "desktop_look", {})
            if reason == "changing":
                assert "# changed since" in next_look.text
                assert f"[{ref}]" not in next_look.text
                assert "refs withdrawn" in diff.text
            else:
                assert "# changed since" not in next_look.text
                assert "# no change" not in next_look.text
                assert _ref(next_look.text, "Action 10") == ref
                driver.status = "Three"
                last = await tools.call(_RUN, "desktop_look", {})
                assert "# changed since" in last.text
                assert f"[{ref}]" not in last.text
        finally:
            await service.close()

    asyncio.run(verify())
