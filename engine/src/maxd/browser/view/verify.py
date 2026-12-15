"""Pure: what a click, type or select changed, read from two views (task 327).

After ``browser_act`` clicks, types or selects, the result opens with a short
check of the step: the URL, the document title, the focused element and the
visible lines that appeared or went away. It is read from the view before the
act (the run's diff base) and the settled view after it, both already in hand,
so it costs no extra round trip to the browser. Everything in it comes from
the page, so the adapter fences it as untrusted like the view itself.
"""

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from maxd.browser.snapshot import parse_snapshot
from maxd.browser.view.render import PreviousView

#: The step kinds whose effect the result checks.
VERIFIED_ACTIONS = frozenset({"click", "type", "select"})
#: The most added or removed lines the check lists, each way.
MAX_CHANGED_LINES = 8
#: The longest line, title or URL the check quotes.
MAX_QUOTED_CHARS = 160
#: The longest step check, whole: the check sits in front of the view, so it
#: never grows past this even on a page that changed everywhere.
MAX_CHECK_CHARS = 4096

_TITLE = "# document title: "
_ACTIVE = " [active]"
_REF = re.compile(r" \[ref=[^\]]+\]")


@dataclass(frozen=True, slots=True)
class PageState:
    """One view reduced to what a step check compares."""

    url: str
    title: str
    #: The focused element's line, with its ref, or empty when nothing has focus.
    focused: str
    #: The visible lines without refs, in page order.
    lines: tuple[str, ...]


def _clip(text: str) -> str:
    one = " ".join(text.split())
    if len(one) <= MAX_QUOTED_CHARS:
        return one
    return one[: MAX_QUOTED_CHARS - 1] + "…"


def _focus(role: str, name: str, ref: str | None) -> str:
    """The focused element by role, name and ref; never the value typed into it."""
    named = f'{role} "{name}"' if name else role
    return f"{named} [ref={ref}]" if ref is not None else named


def page_state(url: str, body: str) -> PageState:
    """The state a rendered view body shows (its header, its lines, its ``[active]`` line)."""
    title = ""
    for raw in body.split("\n"):
        if raw.startswith(_TITLE):
            title = raw.removeprefix(_TITLE)
            break
    focused = ""
    lines: list[str] = []
    for line in parse_snapshot(body):
        bare = line.text.strip().removeprefix("- ")
        if "active" in line.attrs and not focused:
            focused = _focus(line.role, line.name, line.ref)
        lines.append(_REF.sub("", bare).replace(_ACTIVE, ""))
    return PageState(url, title, focused, tuple(lines))


def redacted_states(
    before: PreviousView | None, after: PreviousView, redact: Callable[[str], str]
) -> tuple[PageState | None, PageState]:
    """The two states a step check compares, redacted in full before the check clips
    a URL or a line (task 639). The bodies were redacted when rendered; redacting
    them again catches a value filled since the earlier one was kept."""
    earlier = None if before is None else page_state(redact(before.url), redact(before.body))
    return earlier, page_state(redact(after.url), redact(after.body))


def wants_check(actions: Sequence[str]) -> bool:
    """Whether an act batch has a step whose effect is checked."""
    return any(action in VERIFIED_ACTIONS for action in actions)


def _changed(label: str, before: str, after: str) -> str:
    if before == after:
        return f"{label} unchanged: {_clip(after)}" if after else f"{label}: none"
    return f"{label} changed: {_clip(before) or 'none'} -> {_clip(after) or 'none'}"


def _listed(sign: str, lines: Sequence[str]) -> list[str]:
    shown = [f"{sign} {_clip(line)}" for line in lines[:MAX_CHANGED_LINES]]
    if len(lines) > MAX_CHANGED_LINES:
        shown.append(f"{sign} … {len(lines) - MAX_CHANGED_LINES} more")
    return shown


def text_delta(before: Sequence[str], after: Sequence[str]) -> tuple[list[str], list[str]]:
    """Lines only ``after`` has, and lines only ``before`` has, as multisets in page order."""
    left = Counter(before)
    added: list[str] = []
    for line in after:
        if left[line] > 0:
            left[line] -= 1
        else:
            added.append(line)
    right = Counter(after)
    removed: list[str] = []
    for line in before:
        if right[line] > 0:
            right[line] -= 1
        else:
            removed.append(line)
    return added, removed


def render_verification(before: PageState | None, after: PageState) -> str:
    """The step check the act result opens with, before it is fenced."""
    if before is None:
        return "\n".join(
            (
                "# step check (no earlier view to compare with):",
                f"url: {_clip(after.url)}",
                f"title: {_clip(after.title) or 'none'}",
                f"focus: {_clip(after.focused) or 'none'}",
            )
        )
    added, removed = text_delta(before.lines, after.lines)
    if before.url != after.url:
        # A new page: listing every line would repeat the view below it.
        text = "visible text: a new page; see the view below"
    elif not added and not removed:
        # The settle window may have ended before the page reacted: a
        # delayed navigation or a late submit starts after it, so the
        # check says "yet" and the model looks again before submitting again.
        text = "visible text: no change yet; look again before submitting again"
    else:
        text = f"visible text: +{len(added)} -{len(removed)} lines"
    rendered = "\n".join(
        (
            "# step check since the last view:",
            _changed("url", before.url, after.url),
            _changed("title", before.title, after.title),
            _changed("focus", before.focused, after.focused),
            text,
            *(() if before.url != after.url else (*_listed("+", added), *_listed("-", removed))),
        )
    )
    if len(rendered) <= MAX_CHECK_CHARS:
        return rendered
    return rendered[: MAX_CHECK_CHARS - 1] + "…"
