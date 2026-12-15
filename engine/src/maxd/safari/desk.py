"""The owner's Safari, reached through ``osascript``: which tab a run works in,
opening an address there, and the page script run in that tab with Safari's
``do JavaScript``.

Safari's own windows, its signed-in sites and its AutoFill are the owner's:
Max drives the tab they are in and never another session. Two settings are
the owner's to turn on once, never Max's: macOS's Automation permission for
Max to send Apple events to Safari, and Safari's "Allow JavaScript from Apple
Events". Without either, a call says which and where, and nothing is changed.
"""

import asyncio
import hashlib
import json
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import NoReturn

from pydantic import BaseModel, ConfigDict, ValidationError

from maxd.json_types import JsonObject
from maxd.safari.osascript import (
    JAVASCRIPT_SETTING,
    SAFARI_SCRIPT,
    PageRule,
    SafariError,
    ScriptRunner,
    run_safari_script,
    safari_error,
)
from maxd.safari.page_script import page_command
from maxd.safari.types import (
    ForeignReply,
    PageRead,
    PlaceReply,
    ReadReply,
    StepAnswer,
    StepReply,
    TabPin,
)

#: How often a wait reads the tab, and how long a page is given to load.
POLL_S = 0.25
LOAD_S = 20.0
#: How long a page is given to settle after a step.
SETTLE_S = 3.0
#: The runs whose tab Max keeps in mind; the oldest is forgotten past this.
KEPT_RUNS = 64
#: How many times a read follows a tab that went to another page.
MOVES = 3

#: What a run is told when its tab can no longer be told apart from the owner's.
TAB_LOST = (
    "Max can no longer tell which Safari tab is this run's: the owner moved or "
    "closed tabs in its window, or the page went to another site. Max reads "
    "and acts in no other tab: open the page you need with safari_open."
)


def _token() -> str:
    """A new marker for a run's tab."""
    return secrets.token_hex(16)


def _layout(tab: int, tabs: tuple[str, ...]) -> str:
    """A digest of where a run's tab stands among its window's other tabs.

    Closing, adding or moving a tab before it, or anything that shifts
    its index, changes it. Kept as a digest, so the addresses of the
    owner's other tabs are never kept.
    """
    others = [url for index, url in enumerate(tabs, start=1) if index != tab]
    return hashlib.sha256(json.dumps([tab, len(tabs), others]).encode()).hexdigest()


class _Answer(BaseModel):
    """Safari's answer to the script above, before the page's answer is read."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    running: bool = True
    window: int | None = None
    tab: int | None = None
    url: str = ""
    gone: bool = False
    moved: bool = False
    out: str | None = None
    #: The addresses of every tab of the window, for :func:`_layout`.
    tabs: tuple[str, ...] = ()
    #: ``open`` loaded the run's own tab again, so it keeps its marker.
    same: bool = False


@dataclass
class _Run:
    """What Max keeps of one run's Safari: the tab, and the latest read of it."""

    pin: TabPin
    read: PageRead | None


class SafariDesk:
    """The owner's Safari, one tab per run.

    Not safe for two calls of one run at once; the tools that use it run
    one after another.
    """

    def __init__(self, runner: ScriptRunner = run_safari_script) -> None:
        self._runner = runner
        self._runs: OrderedDict[str, _Run] = OrderedDict()

    def pinned(self, run_id: str) -> TabPin | None:
        """The tab this run works in, once it has one."""
        chat = self._runs.get(run_id)
        return None if chat is None else chat.pin

    def last_read(self, run_id: str) -> PageRead | None:
        """The run's latest read of its tab."""
        chat = self._runs.get(run_id)
        return None if chat is None else chat.read

    def forget(self, run_id: str) -> None:
        """Drop what Max keeps of a run's tab, as when the run ends."""
        self._runs.pop(run_id, None)

    def _keep(self, run_id: str, chat: _Run) -> None:
        self._runs[run_id] = chat
        self._runs.move_to_end(run_id)
        while len(self._runs) > KEPT_RUNS:
            self._runs.popitem(last=False)

    async def _call(self, argv: tuple[str, ...]) -> _Answer:
        said = await self._runner(SAFARI_SCRIPT, argv)
        try:
            return _Answer.model_validate_json(said)
        except ValidationError as error:
            raise SafariError("Safari's answer could not be read.", "unreadable") from error

    async def front(self, run_id: str) -> TabPin:
        """The run's tab: the one it worked in, else the front window's current one."""
        pin = self.pinned(run_id)
        if pin is not None:
            return pin
        answer = await self._call(("front",))
        if not answer.running:
            raise SafariError(
                "Safari is not running: open a page with safari_open first.", "not_running"
            )
        if answer.window is None or answer.tab is None:
            raise SafariError(
                "Safari has no window: open a page with safari_open first.", "no_window"
            )
        pin = TabPin(
            window=answer.window,
            tab=answer.tab,
            url=answer.url,
            token=_token(),
            layout=_layout(answer.tab, answer.tabs),
        )
        self._keep(run_id, _Run(pin=pin, read=None))
        return pin

    async def open(self, run_id: str, url: str, rule: PageRule) -> TabPin:
        """Load ``url`` and keep its tab for the run.

        The tab Max opened for the run before is loaded again while it
        still shows the page Max last saw there; otherwise a new tab is
        opened. A tab the owner had open is never loaded over: the tab
        is loaded again only while it still carries the run's marker.
        """
        refusal = rule(url)
        if refusal is not None:
            raise SafariError(
                f"Max does not open this address in Safari ({refusal}).", "refused_page"
            )
        pin = self.pinned(run_id)
        reuse = pin is not None and pin.opened
        answer = await self._call(
            (
                "open",
                url,
                "same" if reuse else "new",
                "" if pin is None else str(pin.window),
                "" if pin is None else str(pin.tab),
                "" if pin is None else pin.url,
                "" if pin is None else pin.token,
            )
        )
        if answer.window is None or answer.tab is None:
            raise SafariError("Safari did not say which tab it opened.", "no_tab")
        opened = TabPin(
            window=answer.window,
            tab=answer.tab,
            url=url,
            opened=True,
            token=pin.token if answer.same and pin is not None else _token(),
            layout=_layout(answer.tab, answer.tabs),
        )
        self._keep(run_id, _Run(pin=opened, read=None))
        await self._loaded(run_id, rule)
        return self.pinned(run_id) or opened

    async def _page(
        self, run_id: str, command: JsonObject, rule: PageRule, strict: bool
    ) -> tuple[str, str]:
        """The page script's answer in the run's tab, and the address Safari gave.

        The script runs only in the tab carrying the run's marker. A tab
        without it (a fresh pin, or one that went to another site) is
        taken as the run's only while the window's other tabs stand as
        they did, so an index that shifted onto a tab of the owner's is
        refused (task 634 review); a step never takes a tab on.

        A takeover holds only for the address it was checked on: a tab
        that moved meanwhile is checked again from the start, and the
        call that takes it on checks the other tabs once more. A tab
        that lost its marker and is taken on again is never loaded over
        by ``open``, which opens a new one instead, since a twin of the
        owner's on the same address looks the same (recheck-634-r2).
        """
        pin = await self.front(run_id)
        expected = pin.url
        adopt = False
        for _attempt in range(MOVES + 1):
            if not expected:
                _no_page()
            _own_address_allowed(expected, rule)
            marked: JsonObject = {**command, "tab": pin.token, "adopt": adopt}
            answer = await self._call(
                ("js", str(pin.window), str(pin.tab), expected, page_command(marked))
            )
            if answer.gone:
                self._runs.pop(run_id, None)
            _refuse_gone_or_moved(answer, strict)
            if answer.moved:
                expected, adopt = answer.url, False
                continue
            if not answer.out:
                raise SafariError(JAVASCRIPT_SETTING, "javascript_off")
            layout = _layout(pin.tab, answer.tabs)
            if adopt and layout != pin.layout:
                raise SafariError(TAB_LOST, "tab_lost")
            if _foreign(answer.out):
                if strict:
                    raise SafariError(
                        "The Safari tab changed since you last read it: safari_read "
                        "it again before acting.",
                        "page_moved",
                    )
                if adopt or layout != pin.layout:
                    raise SafariError(TAB_LOST, "tab_lost")
                adopt = True
                continue
            kept = _reached(pin, answer.url, layout, adopt)
            self._keep(run_id, _Run(pin=kept, read=self.last_read(run_id)))
            return answer.out, answer.url
        raise SafariError("The Safari tab kept going to other pages: read it again.", "page_moved")

    async def read(self, run_id: str, limit: int, text_chars: int, rule: PageRule) -> PageRead:
        """The elements and the visible text of the run's tab."""
        said, address = await self._page(
            run_id, {"op": "read", "limit": limit, "text_chars": text_chars}, rule, False
        )
        reply = _parsed(ReadReply, said)
        if not reply.ok or reply.page is None:
            raise SafariError(
                "The page did not let Max read it: its own script stood in the way.",
                "page_refused",
            )
        _own_address_allowed(reply.page.url, rule)
        pin = await self.front(run_id)
        read = reply.page
        self._keep(
            run_id,
            _Run(pin=pin.model_copy(update={"url": address}), read=read),
        )
        return read

    async def step(self, run_id: str, command: JsonObject, rule: PageRule) -> StepAnswer:
        """One step in the run's tab, which still shows the page it was read on."""
        said, _ = await self._page(run_id, {"op": "step", "step": command}, rule, True)
        reply = _parsed(StepReply, said)
        if not reply.ok or reply.step is None:
            raise SafariError(
                "The page did not take the step: its own script stood in the way.",
                "page_refused",
            )
        return reply.step

    async def place(self, run_id: str, text_chars: int, rule: PageRule) -> PlaceReply:
        """Where the run's tab is now."""
        said, _ = await self._page(run_id, {"op": "where", "text_chars": text_chars}, rule, False)
        reply = _parsed(PlaceReply, said)
        if not reply.ok:
            raise SafariError(
                "The page did not say where it is: its own script stood in the way.",
                "page_refused",
            )
        _own_address_allowed(reply.url, rule)
        return reply

    async def settle(self, run_id: str, text_chars: int, rule: PageRule) -> PlaceReply:
        """Wait for the tab to settle after a step, at most :data:`SETTLE_S`.

        A page that loads is waited for; one whose address and text stay
        as they were for two reads in a row is taken as it is.
        """
        ends = time.monotonic() + SETTLE_S
        before = await self.place(run_id, text_chars, rule)
        while time.monotonic() < ends:
            await asyncio.sleep(POLL_S)
            now = await self.place(run_id, text_chars, rule)
            if now.ready == "complete" and (now.url, now.text) == (before.url, before.text):
                return now
            before = now
        return before

    async def _loaded(self, run_id: str, rule: PageRule) -> None:
        """Wait until the run's tab finished loading, at most :data:`LOAD_S`."""
        ends = time.monotonic() + LOAD_S
        while time.monotonic() < ends:
            place = await self.place(run_id, 0, rule)
            if place.ready == "complete":
                return
            await asyncio.sleep(POLL_S)


def _reached(pin: TabPin, url: str, layout: str, adopt: bool) -> TabPin:
    """The pin once the page script ran in its tab; a marked tab taken on again
    is no longer loaded over (recheck-634-r2)."""
    opened = pin.opened and not (adopt and pin.marked)
    return pin.model_copy(update={"url": url, "layout": layout, "opened": opened, "marked": True})


def _refuse_gone_or_moved(answer: _Answer, strict: bool) -> None:
    """Refuse a closed tab, and in a step one that shows another page."""
    if answer.gone:
        raise SafariError(
            "The Safari tab this run worked in is closed: safari_read reads the front tab again.",
            "tab_closed",
        )
    if answer.moved and strict:
        raise SafariError(
            "The Safari tab shows another page than the one you last read: "
            "safari_read it again before acting.",
            "page_moved",
        )


def _no_page() -> NoReturn:
    raise SafariError(
        "Max does not read or act on the page of this Safari tab (the tab shows "
        "no page): open another with safari_open.",
        "refused_page",
    )


def _foreign(said: str) -> bool:
    """Whether the page script said the tab does not carry the run's marker."""
    try:
        return ForeignReply.model_validate(json.loads(said)).foreign
    except (ValueError, ValidationError):
        return False


def _own_address_allowed(url: str, rule: PageRule) -> None:
    """Refuse what a document says of itself when its own address is not allowed."""
    refusal = rule(url)
    if refusal is not None:
        raise SafariError(
            f"Max does not read or act on the page of this Safari tab ({refusal}): "
            "open another with safari_open.",
            "refused_page",
        )


def _parsed[Reply: BaseModel](model: type[Reply], said: str) -> Reply:
    """The page script's answer as ``model``; one that is not is an error."""
    try:
        return model.model_validate(json.loads(said))
    except (ValueError, ValidationError) as error:
        raise SafariError(
            "The page answered Max's script with something it could not read.",
            "unreadable",
        ) from error


__all__ = [
    "JAVASCRIPT_SETTING",
    "TAB_LOST",
    "SafariDesk",
    "SafariError",
    "run_safari_script",
    "safari_error",
]
