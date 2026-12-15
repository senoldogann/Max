"""A filled secret is redacted from the browser view before the view clips page text.

Found by fix-354-r2 (the desktop half): a clip cut a filled secret before the run's
redaction ran, so the redaction no longer matched and the cut prefix reached the model.
The browser clips a view line and a find hit at 400 characters and a step-check line
at 160 (task 639).
"""

import asyncio
import re
from collections.abc import Callable, Sequence
from typing import cast

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import RunActivity
from maxd.browser.driver import ActResult, ChromeSession, ElementRef, RawSnapshot, Step, StepResult
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.view import BrowserView

_URL = "https://shop.example/account"
#: Longer than 80 characters, no part of it ordinary page text.
_SECRET = "Pw-" + "".join(chr(97 + (index * 7) % 26) for index in range(117))
#: A name long enough that the textbox's echoed value crosses the 400-character line clip.
_LONG_NAME = "Show the password you typed " + "x" * 300
#: A plain name: the echoed value still crosses the 160-character step-check clip.
_SHOW_NAME = "Show the password you typed in plain text"


def _page(name: str, value: str) -> str:
    echoed = f": {value}" if value else ""
    return (
        "- main [ref=e1] [box=0,0,1280,800]:\n"
        f'  - textbox "{name}" [ref=e5] [box=10,100,300,32]{echoed}\n'
    )


class _NoDownloads:
    async def finish(self, run_id: str, timeout_s: float) -> None:
        return None


class _Session:
    """One run's page; an act replaces it with ``after``."""

    def __init__(self, text: str, after: str = "", url: str = _URL) -> None:
        self.text = text
        self.url = url
        self.after = after
        self.engine_ports = frozenset({8770})
        self.files = _NoDownloads()

    def generation(self, run_id: str) -> int:
        return 0

    def notices(self, run_id: str) -> tuple[str, ...]:
        return ()

    async def plan(self, run_id: str, step: Step, expected: ElementRef | None) -> ActionIdentity:
        return ActionIdentity(_URL, "textbox", "Password", ())

    async def approved_snapshot(
        self, run_id: str, approved: ApprovedRead, links: bool = False
    ) -> RawSnapshot:
        return await self.snapshot(run_id)

    async def snapshot(self, run_id: str) -> RawSnapshot:
        return RawSnapshot(
            text=self.text,
            url=self.url,
            title="",
            viewport_width=1280,
            viewport_height=800,
            scroll_x=0,
            scroll_y=0,
            secret_refs=frozenset(),
            served_from="93.184.216.34",
        )

    async def act_checked(
        self,
        run_id: str,
        steps: Sequence[Step],
        approved: Sequence[ActionIdentity] | None,
        live: Sequence[Callable[[], bool] | None] | None,
        commits: Sequence[bool] | None,
    ) -> ActResult:
        self.text = self.after
        return ActResult(
            results=tuple(
                StepResult(index, step.action, True, True, 0, 0, None, None)
                for index, step in enumerate(steps)
            ),
            settled=True,
        )


def _filled() -> RunActivity:
    activity = RunActivity()
    activity.add_secret(_SECRET)
    return activity


def _without_nonce(text: str) -> str:
    return re.sub(r'nonce="[0-9a-f]+"', "", text)


def _assert_no_prefix(text: str) -> None:
    """Not even the first 12 characters of the secret show, and the redaction marker does."""
    assert _SECRET[:12] not in text
    assert "[redacted]" in text


def test_a_long_secret_echoed_in_a_text_input_is_redacted_from_the_view() -> None:
    async def scenario() -> None:
        activity = _filled()
        session = _Session(_page(_LONG_NAME, _SECRET))
        view = BrowserView(cast(ChromeSession, session), "run-a", activity.redact)
        # The registry redacts every result once more, as the tool call does.
        looked = activity.redact(await view.look_approved(ApprovedRead(_URL, False)))
        _assert_no_prefix(looked)

    asyncio.run(scenario())


def test_a_long_secret_echoed_in_a_text_input_is_redacted_from_a_find() -> None:
    async def scenario() -> None:
        activity = _filled()
        session = _Session(_page(_LONG_NAME, _SECRET))
        view = BrowserView(cast(ChromeSession, session), "run-a", activity.redact)
        found = activity.redact(await view.find("Show the password", ApprovedRead(_URL, False)))
        assert "1 matching lines" in found
        _assert_no_prefix(found)

    asyncio.run(scenario())


def test_a_long_secret_typed_into_a_text_input_is_redacted_from_the_step_check() -> None:
    async def scenario() -> None:
        activity = _filled()
        session = _Session(_page(_SHOW_NAME, ""), after=_page(_SHOW_NAME, _SECRET))
        view = BrowserView(cast(ChromeSession, session), "run-a", activity.redact)
        await view.look_approved(ApprovedRead(_URL, False))
        acted = activity.redact(await view.act([Step(action="type", ref="e5", text="anything")]))
        assert "# step check since the last view:" in acted
        check = acted.split("# step check since the last view:", 1)[1].split("</untrusted", 1)[0]
        _assert_no_prefix(check)

    asyncio.run(scenario())


def test_a_view_without_a_filled_secret_is_unchanged() -> None:
    async def scenario() -> None:
        page = _page(_LONG_NAME, _SECRET)
        plain = BrowserView(cast(ChromeSession, _Session(page)), "run-a", str)
        redacting = BrowserView(cast(ChromeSession, _Session(page)), "run-a", RunActivity().redact)
        first = await plain.look_approved(ApprovedRead(_URL, False))
        second = await redacting.look_approved(ApprovedRead(_URL, False))
        assert _without_nonce(first) == _without_nonce(second)
        assert _SECRET[:12] in second

    asyncio.run(scenario())


def test_a_long_secret_in_the_page_address_is_redacted_from_the_step_check() -> None:
    """A GET form submit leaves the value in the URL; the check clips a URL at 160."""

    async def scenario() -> None:
        activity = _filled()
        url = f"{_URL}?return=/orders/recent/summary&remember=1&password={_SECRET}"
        session = _Session(_page(_SHOW_NAME, ""), after=_page(_SHOW_NAME, "done"), url=url)
        view = BrowserView(cast(ChromeSession, session), "run-a", activity.redact)
        await view.look_approved(ApprovedRead(url, False))
        acted = activity.redact(await view.act([Step(action="click", ref="e5")]))
        check = acted.split("# step check since the last view:", 1)[1].split("</web_content", 1)[0]
        assert "url unchanged: " in check
        _assert_no_prefix(check)

    asyncio.run(scenario())
