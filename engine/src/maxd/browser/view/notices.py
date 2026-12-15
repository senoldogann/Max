"""Pure: what the model reads about tabs, dialogs and pages Max did not read (task 203).

Notices quote page-controlled text (a dialog's message, a new tab's URL),
so they are fenced as untrusted like the page itself. A page the run
reached by a click or a redirect is withheld when it sits on the owner's
own network and the gate never saw it there: the model is told to look,
and the look goes through the gate as System settings. maxd's own pages
are never read.
"""

from collections.abc import Callable

from maxd.browser.driver import RawSnapshot
from maxd.browser.driver.page_events import Notice
from maxd.browser.driver.read import MOVED_TO_LOCAL
from maxd.browser.snapshot import fence_untrusted
from maxd.local_network import is_engine_url, served_locally

ENGINE_PAGE = "error [engine_page]: Max does not open or read its own engine's pages"


def page_is_local(snapshot: RawSnapshot) -> bool:
    """Whether the page sits on the owner's network, by its URL or its server's address.

    A web page whose server Max does not know counts as local.
    """
    return served_locally(snapshot.url, snapshot.served_from)


def withheld(snapshot: RawSnapshot, gate_saw_local: bool, engine_ports: frozenset[int]) -> str:
    """Why the page is not shown, or ``""`` when it may be shown.

    ``gate_saw_local`` says the gate already judged a local page for the
    call that led here (a navigate to a local URL, a look at a local page,
    or an act that started on one).
    """
    if is_engine_url(snapshot.url, engine_ports):
        return ENGINE_PAGE
    if page_is_local(snapshot) and not gate_saw_local:
        return MOVED_TO_LOCAL
    return ""


def render_notices(
    url: str, notices: tuple[Notice, ...], nonce: str, redact: Callable[[str], str]
) -> str:
    """The notices since the last view, fenced, then a newline; ``""`` without any.

    A dialog's message is redacted with ``redact`` before it is cut (task 639)."""
    if not notices:
        return ""
    lines = (notice if isinstance(notice, str) else notice.line(redact) for notice in notices)
    body = "\n".join(("# since the last view:", *(f"- {line}" for line in lines)))
    return fence_untrusted(url, body, nonce) + "\n"
