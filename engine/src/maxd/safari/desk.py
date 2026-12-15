# ruff: noqa: E501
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
import json
import re
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, ValidationError

from maxd.json_types import JsonObject
from maxd.safari.page_script import page_command
from maxd.safari.types import (
    PageRead,
    PlaceReply,
    ReadReply,
    StepAnswer,
    StepReply,
    TabPin,
)

#: How long one ``osascript`` call to Safari may take.
CALL_TIMEOUT_S = 20.0
#: How often a wait reads the tab, and how long a page is given to load.
POLL_S = 0.25
LOAD_S = 20.0
#: How long a page is given to settle after a step.
SETTLE_S = 3.0
#: The runs whose tab Max keeps in mind; the oldest is forgotten past this.
KEPT_RUNS = 64
#: How many times a read follows a tab that went to another page.
MOVES = 3
#: What Safari 26 answers ``do JavaScript`` while "Allow JavaScript from
#: Apple Events" is off: error 8, in English whatever the Mac's language.
JAVASCRIPT_OFF = 8
_JAVASCRIPT_OFF_WORDS = "Allow JavaScript from Apple Events"
#: The error number at the end of osascript's message.
_ERROR_NUMBER = re.compile(r"\((-?\d{1,6})\)\s*$")
_NOT_RUNNING = -600
_NOT_ALLOWED = -1743

#: What the owner turns on once, for Max to read and act in Safari's pages.
JAVASCRIPT_SETTING = (
    "Safari did not run Max's script in the page. The owner turns this on "
    "once (Max never does): in Safari, Settings > Advanced, tick “Show "
    "features for web developers”, then Settings > Developer, tick “Allow "
    "JavaScript from Apple Events”. Tell the owner exactly that, in one line. "
    "Until then Max can use its own browser."
)

#: Whether Max may read and act on a page of Safari, by its address: ``None``
#: when it may, else why not (a blocked host, a host outside the run's rules).
type PageRule = Callable[[str], str | None]
#: Runs one script in Safari and returns what it printed; a failure raises
#: :class:`SafariError`. Injected so a unit test needs no Safari.
type ScriptRunner = Callable[[str, tuple[str, ...]], Awaitable[str]]


class SafariError(Exception):
    """A Safari call failed, with a stable code and words for the model."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


def safari_error(stderr: str, op: str) -> SafariError:
    """What a failed call to Safari means, read from its error number.

    macOS writes its messages in the owner's language, so the number at
    the end is what is read.
    """
    found = _ERROR_NUMBER.search(stderr.strip())
    number = None if found is None else int(found.group(1))
    if number == _NOT_ALLOWED:
        return SafariError(
            "macOS does not let Max control Safari: the owner allows Max under "
            "System Settings > Privacy & Security > Automation > Safari. Tell "
            "them so in one line; do not retry until then.",
            "not_allowed",
        )
    if number == _NOT_RUNNING:
        return SafariError(
            "Safari is not running: open a page with safari_open first.", "not_running"
        )
    if op == "js" and (number == JAVASCRIPT_OFF or _JAVASCRIPT_OFF_WORDS in stderr):
        return SafariError(JAVASCRIPT_SETTING, "javascript_off")
    return SafariError("Safari refused the call.", "refused")


async def run_safari_script(script: str, argv: tuple[str, ...]) -> str:
    """Run ``script`` in Swift for Automation and return its printed answer.

    The script goes in on stdin, and no argument reaches a shell, so a
    page's address never stands in a process list as code.
    """
    try:
        process = await asyncio.create_subprocess_exec(
            "/usr/bin/osascript",
            "-l",
            "JavaScript",
            "-",
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as error:
        raise SafariError("Max could not run osascript on this Mac.", "unavailable") from error
    try:
        out, err = await asyncio.wait_for(
            process.communicate(script.encode()), timeout=CALL_TIMEOUT_S
        )
    except TimeoutError:
        process.kill()
        await process.wait()
        raise SafariError(
            "Safari did not answer: it may be showing a dialog. Look again.", "timeout"
        ) from None
    if process.returncode != 0:
        raise safari_error(err.decode(errors="replace"), argv[0])
    return out.decode(errors="replace")


#: The script that reaches Safari: ``front`` names the tab a run starts in;
#: ``open`` loads an address in the run's own tab while it still shows what
#: Max last saw there, else in a new tab, never over a tab of the owner's;
#: ``js`` runs a page script in the run's tab while it still shows the
#: address Max last saw there.
_SAFARI = r"""
function run(argv) {
  const safari = Application("Safari");
  const op = argv[0];
  const place = (w, t) => JSON.stringify({ window: w.id(), tab: t.index(), url: String(t.url() || "") });
  const windowOf = (id) => {
    if (!id) return null;
    try { const w = safari.windows.byId(Number(id)); w.id(); return w; } catch (error) { return null; }
  };
  const frontWindow = () => {
    for (const w of safari.windows()) {
      try { w.currentTab(); return w; } catch (error) { continue; }
    }
    return null;
  };
  if (op === "front") {
    if (!safari.running()) return JSON.stringify({ running: false });
    const w = frontWindow();
    return w ? place(w, w.currentTab()) : JSON.stringify({ running: true });
  }
  if (op === "open") {
    const url = argv[1];
    const own = windowOf(argv[3]);
    const index = Number(argv[4]);
    if (argv[2] === "same" && own && index >= 1 && index <= own.tabs.length) {
      const tab = own.tabs[index - 1];
      if (String(tab.url() || "") === argv[5]) {
        tab.url = url;
        return place(own, tab);
      }
    }
    const w = own || frontWindow();
    if (!w) {
      safari.Document().make();
      const made = frontWindow();
      made.currentTab().url = url;
      return place(made, made.currentTab());
    }
    const tab = safari.Tab({ url: url });
    w.tabs.push(tab);
    w.currentTab = tab;
    return place(w, w.currentTab());
  }
  if (op === "js") {
    const w = windowOf(argv[1]);
    if (!w) return JSON.stringify({ gone: true });
    const index = Number(argv[2]);
    if (index < 1 || index > w.tabs.length) return JSON.stringify({ gone: true });
    const tab = w.tabs[index - 1];
    const url = String(tab.url() || "");
    if (argv[3] !== "" && url !== argv[3]) return JSON.stringify({ moved: true, url: url });
    const out = safari.doJavaScript(argv[4], { in: tab });
    return JSON.stringify({ url: url, out: out === undefined || out === null ? "" : String(out) });
  }
  return JSON.stringify({ unknown: op });
}
"""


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
        said = await self._runner(_SAFARI, argv)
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
        pin = TabPin(window=answer.window, tab=answer.tab, url=answer.url)
        self._keep(run_id, _Run(pin=pin, read=None))
        return pin

    async def open(self, run_id: str, url: str, rule: PageRule) -> TabPin:
        """Load ``url`` and keep its tab for the run.

        The tab Max opened for the run before is loaded again while it
        still shows the page Max last saw there; otherwise a new tab is
        opened. A tab the owner had open is never loaded over.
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
            )
        )
        if answer.window is None or answer.tab is None:
            raise SafariError("Safari did not say which tab it opened.", "no_tab")
        opened = TabPin(window=answer.window, tab=answer.tab, url=url, opened=True)
        self._keep(run_id, _Run(pin=opened, read=None))
        await self._loaded(run_id, rule)
        return self.pinned(run_id) or opened

    async def _page(
        self, run_id: str, command: JsonObject, rule: PageRule, strict: bool
    ) -> tuple[str, str]:
        """The page script's answer in the run's tab, and the address Safari gave."""
        pin = await self.front(run_id)
        expected = pin.url
        for _attempt in range(MOVES):
            refusal = rule(expected) if expected else "the tab shows no page"
            if refusal is not None:
                raise SafariError(
                    f"Max does not read or act on the page of this Safari tab "
                    f"({refusal}): open another with safari_open.",
                    "refused_page",
                )
            answer = await self._call(
                ("js", str(pin.window), str(pin.tab), expected, page_command(command))
            )
            if answer.gone:
                self._runs.pop(run_id, None)
                raise SafariError(
                    "The Safari tab this run worked in is closed: safari_read reads "
                    "the front tab again.",
                    "tab_closed",
                )
            if answer.moved and strict:
                raise SafariError(
                    "The Safari tab shows another page than the one you last read: "
                    "safari_read it again before acting.",
                    "page_moved",
                )
            if answer.moved:
                expected = answer.url
                continue
            if not answer.out:
                raise SafariError(JAVASCRIPT_SETTING, "javascript_off")
            self._keep(
                run_id,
                _Run(pin=pin.model_copy(update={"url": answer.url}), read=self.last_read(run_id)),
            )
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
    "SafariDesk",
    "SafariError",
    "run_safari_script",
]
