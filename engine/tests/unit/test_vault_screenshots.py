"""A screenshot is refused when its secret-field mask cannot be built (task 310).

The tool path is the same one the integration test exercises for the
happy path; here the snapshot read fails, so the tool must refuse
instead of taking the screenshot unmasked (finding 11). The lazy
browser re-opens a blank tab when a page closes, so a failing
snapshot cannot be arranged against a real browser — the failure is
injected with a session that raises.
"""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.upload_read import UploadFiles
from maxd.browser.driver import BrowserDriverError
from maxd.browser.service import BrowserService
from maxd.browser.view import ViewToken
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

    async def served_locally(self) -> bool:
        raise BrowserDriverError("the tab is gone")


class _FailingBrowser:
    """Just enough of BrowserService for gated_read plus the snapshot."""

    engine_ports: tuple[int, ...] = ()

    @asynccontextmanager
    async def actions(self, run_id: str):  # type: ignore[no-untyped-def] # test double: untyped context manager
        yield

    def view(self, run_id: str) -> _FailingView:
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
