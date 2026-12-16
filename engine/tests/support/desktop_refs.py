"""Drive a real DesktopTools registry from deterministic AX snapshots."""

import asyncio
from time import monotonic

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.desktop.service import DesktopService, Snapshot
from maxd.desktop.view import AxNode
from support.gates import FullAutoGate
from unit.test_desktop_look import DenseDriver


class _ReplayDriver(DenseDriver):
    def __init__(self, root: AxNode) -> None:
        super().__init__()
        self.root = root

    def read(self, app: str | None) -> Snapshot:
        return Snapshot(self.front, 2, self.root, False)


def assert_act_refused(before: AxNode, after: AxNode, refs: tuple[str, ...]) -> None:
    async def verify() -> None:
        run = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
        driver = _ReplayDriver(before)
        service = DesktopService(driver, monotonic)
        tools = DesktopTools(service, FullAutoGate(), None).registry()
        try:
            full = await tools.call(run, "desktop_look", {})
            driver.root = after
            changed = await tools.call(run, "desktop_look", {})
            assert "# changed since" in changed.text
            for ref in refs:
                assert f"[{ref}]" in full.text
                assert f"[{ref}]" not in changed.text
                acted = await tools.call(
                    run, "desktop_act", {"steps": [{"action": "click", "ref": ref}]}
                )
                assert acted.is_error
                assert "Look again and use a reference from the latest desktop view." in acted.text
                assert "Steps completed: 0" in acted.text
            assert not driver.applied
        finally:
            await service.close()

    asyncio.run(verify())
