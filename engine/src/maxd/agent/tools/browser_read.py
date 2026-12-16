"""The gated page read the browser's read tools share: look, find and screenshot."""

import logging
from collections.abc import Awaitable, Callable

from playwright.async_api import Error as PlaywrightError

from maxd.action_identity import TARGET_CHANGED
from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget, refused_result_off_loop
from maxd.agent.tools.registry import ToolResult
from maxd.browser.driver import BrowserClosedError, BrowserDriverError
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.driver.types import ApprovalTargetChangedError
from maxd.browser.failures import closed_hint, failure_code, log_browser_failure
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView
from maxd.local_network import is_engine_url, is_local_url

_LOG = logging.getLogger(__name__)

ENGINE_PAGE = "Max does not open or read its own engine's pages."


def changed() -> ToolResult:
    return ToolResult(TARGET_CHANGED, True)


async def gated_read(
    browser: BrowserService,
    gate: Gate,
    run: RunContext,
    tool: str,
    refusal: str,
    read: Callable[[BrowserView, ApprovedRead], Awaitable[ToolResult]],
) -> ToolResult:
    """Read the run's current page through the gate, as a look.

    The gate sees the page's URL and whether it was served locally; the
    read runs only if the page is still the one the gate judged.
    """
    async with browser.actions(run.run_id):
        view = browser.view(run.run_id, run.activity.redact)
        previous = view.token()
        try:
            url = await view.current_url()
            served_locally = await view.served_locally(url)
        except BrowserDriverError:
            url = None  # The lazy browser has not started yet.
            served_locally = False
    if url is not None and is_engine_url(url, browser.engine_ports):
        return ToolResult(ENGINE_PAGE, True)
    target = ToolTarget(url or "about:blank", "look", local_network=served_locally)
    decision = await gate.check(run, tool, target)
    async with browser.actions(run.run_id):
        if view.changed_since(previous):
            return changed()
        try:
            if denied := await refused_result_off_loop(decision, refusal):
                return denied
            await browser.session()
            if url is not None and (
                view.changed_since(previous) or await view.current_url() != url
            ):
                return changed()
            if denied := await refused_result_off_loop(decision, refusal):
                return denied
            return await read(
                view, ApprovedRead(target.url, target.local_network or is_local_url(target.url))
            )
        except ApprovalTargetChangedError as error:
            return ToolResult(str(error), True)
        except PlaywrightError as error:
            reason = log_browser_failure(tool, error)
            return ToolResult(
                f"The browser could not read this page: {reason}.{closed_hint(reason)}",
                True,
                error_code=failure_code(error),
            )
        except BrowserClosedError as error:
            # The closed result is the whole text, hint included;
            # embedding it read "...read this page: The browser
            # page is closed..." (task 327 round 9).
            return ToolResult(str(error), True, error_code=failure_code(error))
        except BrowserDriverError as error:
            _LOG.warning("browser_tool_failed", extra={"tool": tool, "error": str(error)})
            return ToolResult(
                f"The browser could not read this page: {error}.",
                True,
                error_code=failure_code(error),
            )
