"""How one search is presented (task 354): the matching lines of the full captured view.

Pure, like :mod:`maxd.desktop.view.look`, whose :class:`Presentation` it returns, so the
service fences it the same way as a look.
"""

from collections.abc import Callable

from maxd.desktop.view.look import FENCE_CLOSE, Presentation, refs_in
from maxd.desktop.view.nodes import DesktopView
from maxd.desktop.view.render import search

#: The most matching lines one search shows; the marker names the total
#: when more matched, so the model narrows the query instead of paging.
SEARCH_HIT_LIMIT: int = 20


def search_presentation(
    view: DesktopView, query: str, redact: Callable[[str], str]
) -> Presentation:
    """The elements of the full ``view`` matching ``query``, as one search
    result: at most :data:`SEARCH_HIT_LIMIT` lines, each with its ref and
    nearest named ancestor, and a marker naming how many of the total are
    shown. The search runs on the captured view, never the skeleton-pruned
    one, so an element a skeleton left out is found; the refs shown are the
    ones made actable. ``redact`` is the run's secret redaction: the query is
    matched against redacted text, so neither the lines nor the count tell
    the model anything about a filled value. The marker is Max's own line,
    kept apart for the fence like a look's; hit lines are escaped before the
    budget is checked, and hits drop from the end until marker and body fit
    ``view.limits.max_chars`` whole."""
    hits, total = search(view, query, SEARCH_HIT_LIMIT, redact)
    shown: list[str] = [FENCE_CLOSE.sub(r"<\\/", hit) for hit in hits]
    while True:
        marker = (
            f"# search: showing {len(shown)} of {total}"
            if total > len(shown)
            else f"# search: {total} {'match' if total == 1 else 'matches'}"
        )
        body = "\n".join(shown)
        if len(marker) + 1 + len(body) <= view.limits.max_chars or not shown:
            break
        shown.pop()
    text = f"{marker}\n{body}" if body else marker
    return Presentation("search", text, marker, refs_in(body), frozenset(), frozenset(), False)
