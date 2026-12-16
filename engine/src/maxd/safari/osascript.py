# ruff: noqa: E501
"""Safari over ``osascript``: the one Apple-event script Max runs, its runner, and its errors.

Split out of :mod:`maxd.safari.desk` (task 634). Every value reaches the
script as an ``osascript`` argument, never as script text.
"""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from contextlib import suppress

from maxd.teardown import finish_teardown, start_or_cleanup

#: How long one ``osascript`` call to Safari may take.
CALL_TIMEOUT_S = 20.0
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


async def _reap(process: asyncio.subprocess.Process) -> None:
    """Stop only our script helper and drain its pipes so a full pipe cannot stall wait()."""
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
    await process.communicate()


async def run_safari_script(script: str, argv: tuple[str, ...]) -> str:
    """Run ``script`` in JavaScript for Automation and return its printed answer.

    The script goes in on stdin, and no argument reaches a shell, so a
    page's address never stands in a process list as code.
    """
    try:
        starting = asyncio.create_subprocess_exec(
            "/usr/bin/osascript",
            "-l",
            "JavaScript",
            "-",
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        process = await start_or_cleanup(starting, _reap)
    except OSError as error:
        raise SafariError("Max could not run osascript on this Mac.", "unavailable") from error
    try:
        out, err = await asyncio.wait_for(
            process.communicate(script.encode()), timeout=CALL_TIMEOUT_S
        )
    except BaseException as error:
        await finish_teardown(_reap(process), pending=error)
        if isinstance(error, TimeoutError):
            raise SafariError(
                "Safari did not answer: it may be showing a dialog. Look again.", "timeout"
            ) from None
        raise
    if process.returncode != 0:
        raise safari_error(err.decode(errors="replace"), argv[0])
    return out.decode(errors="replace")


#: The page-side probe ``open`` runs before it loads over a tab: whether
#: the tab carries the run's marker (see :mod:`maxd.safari.page_script`).
#: The token is passed through ``JSON.stringify``, never pasted as text.
_MARKED = (
    "(function (t) { var k = '__maxSafariTab', s = null;"
    " try { s = window.sessionStorage.getItem(k); } catch (e) { s = null; }"
    " return (s === t || window[k] === t) ? '1' : '0'; })"
)

#: The script that reaches Safari: ``front`` names the tab a run starts in;
#: ``open`` loads an address in the run's own tab while it still shows what
#: Max last saw there and still carries the run's marker, else in a new tab,
#: never over a tab of the owner's; ``js`` runs a page script in the run's
#: tab while it still shows the address Max last saw there. Every answer
#: that names a tab carries the addresses of its window's tabs (``tabs``), so
#: Max can tell when the tabs around the run's own moved.
SAFARI_SCRIPT = r"""
function run(argv) {
  const safari = Application("Safari");
  const op = argv[0];
  const MARKED = __MARKED__;
  const urls = (w) => { try { return w.tabs.url().map((u) => String(u || "")); } catch (error) { return []; } };
  const place = (w, t, extra) => JSON.stringify(Object.assign(
    { window: w.id(), tab: t.index(), url: String(t.url() || ""), tabs: urls(w) }, extra || {}));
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
  const marked = (tab, token) => {
    if (!token) return false;
    try { return safari.doJavaScript(MARKED + "(" + JSON.stringify(token) + ")", { in: tab }) === "1"; }
    catch (error) { return false; }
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
      if (String(tab.url() || "") === argv[5] && marked(tab, argv[6])) {
        tab.url = url;
        return place(own, tab, { same: true });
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
    if (argv.length > 5 && argv[5] !== "" && w.tabs.length !== Number(argv[5])) {
      return JSON.stringify({ lost: true, url: url });
    }
    const out = safari.doJavaScript(argv[4], { in: tab });
    return JSON.stringify({ url: url, tabs: urls(w), out: out === undefined || out === null ? "" : String(out) });
  }
  return JSON.stringify({ unknown: op });
}
""".replace("__MARKED__", json.dumps(_MARKED))


__all__ = [
    "CALL_TIMEOUT_S",
    "JAVASCRIPT_SETTING",
    "SAFARI_SCRIPT",
    "PageRule",
    "SafariError",
    "ScriptRunner",
    "run_safari_script",
    "safari_error",
]
