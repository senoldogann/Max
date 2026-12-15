"""What a tab's page asked its servers for in the background: XHR and fetch calls.

Ported from Dot's ``src/dotagent/browser/network.py`` at commit ``c72dfdb3e``
(``Fetched``, ``note_call``, ``hidden_address``, ``call_lines``,
``answer_text``, ``read_answer``): the calls are numbered per tab, only the
page's own scripts' XHR and fetch are kept, an address and a JSON's secret
values are hidden, and the guard prefixes some sites put before their JSON
(``)]}'``) are taken off before it is read.

Read only: nothing is sent again. The calls' own request headers, and so their
sessions, are never shown.
"""

import json
import time
from collections import deque
from collections.abc import Callable, Iterable

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Response

from maxd.browser.watch.secrets import hidden_address, hidden_json, hidden_text
from maxd.json_types import JsonValue

#: The calls a tab keeps, newest last: enough for a page's list and its next pages.
KEPT_CALLS: int = 50
#: The resource types of the calls kept: what a page's own scripts asked for.
BACKGROUND: frozenset[str] = frozenset({"xhr", "fetch"})
#: Most characters one answer shows, so a huge feed cannot fill the model's window.
ANSWER_CHARS: int = 20_000
#: What a capped answer ends with.
CUT: str = "… [answer cut here]"
#: The prefixes some sites put before their JSON so no other site's script can read it.
_GUARDS: tuple[str, ...] = (")]}'", "for(;;);", "while(1);")
_KB: float = 1024.0


class CallGoneError(Exception):
    """An answer the page no longer holds, or one that is no text.

    Raised here rather than as a driver error, so this module stays free of the
    driver (which imports the watcher) and can be tested on its own.
    """


class Fetched:
    """One background call of a page: what was asked, what came back, and the answer
    while the page still keeps it."""

    __slots__ = ("at", "content_type", "method", "number", "response", "size", "status", "url")

    def __init__(
        self,
        number: int,
        method: str,
        url: str,
        status: int,
        content_type: str,
        size: int | None,
        at: float,
        response: Response,
    ) -> None:
        self.number = number
        self.method = method
        self.url = url
        self.status = status
        self.content_type = content_type
        self.size = size
        self.at = at
        self.response = response

    def __repr__(self) -> str:
        return (
            f"Fetched(number={self.number}, method={self.method!r}, "
            f"status={self.status}, content_type={self.content_type!r})"
        )


def note_response(kept: deque[Fetched], response: Response) -> None:
    """Keep ``response`` among a tab's calls when it is one of the page's own.

    A call's number is one more than the newest kept, never one an older call
    had, so a number the run read names the same call once more come and the
    oldest go.
    """
    request = response.request
    if request.resource_type not in BACKGROUND:
        return
    length: str | None = response.headers.get("content-length")
    kept.append(
        Fetched(
            number=kept[-1].number + 1 if kept else 0,
            method=request.method,
            url=response.url,
            status=response.status,
            content_type=(response.headers.get("content-type") or "").split(";")[0].strip(),
            size=int(length) if length is not None and length.isdigit() else None,
            at=time.monotonic(),
            response=response,
        )
    )


def _size(call: Fetched) -> str:
    if call.size is None:
        return ""
    return f" {call.size} B" if call.size < _KB else f" {call.size / _KB:.1f} KB"


def call_lines(
    calls: Iterable[Fetched], needle: str, limit: int, redact: Callable[[str], str]
) -> list[str]:
    """The calls whose hidden address contains ``needle`` (case-insensitive), newest
    first, ``limit`` at most.

    Each line starts with the number :func:`read_answer` reads the call by. The
    match is made on what is shown, never on what is hidden: a run that asked for
    ``access_token=a`` and then ``access_token=ab`` cannot read a hidden value
    letter by letter from which calls are listed. ``redact`` (the run's filled
    values) runs on the address before the match, so a value a GET submit put in
    a URL under any name cannot be read the same way (task 639).
    """
    shown: list[str] = []
    for call in reversed(list(calls)):
        url: str = redact(hidden_address(call.url))
        if needle.casefold() not in url.casefold():
            continue
        kind: str = f" {call.content_type}" if call.content_type else ""
        shown.append(f"#{call.number} {call.method} {call.status}{kind}{_size(call)} {url}")
        if len(shown) >= limit:
            break
    return shown


async def answer_text(call: Fetched, redact: Callable[[str], str]) -> str:
    """What the server answered to ``call``: JSON compactly, any other text as it came.

    A page that let go of the answer (it went on to another document) or an
    answer that is no text fails the call with a line the model can act on.
    """
    try:
        body: bytes = await call.response.body()
    except PlaywrightError as error:
        raise CallGoneError(
            "the page no longer holds this answer (it went on to another page): load the page "
            "again and read the newest call"
        ) from error
    try:
        text: str = body.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CallGoneError(
            f"the answer is not text ({call.content_type or 'unknown type'})"
        ) from error
    return read_answer(text, redact)


def _json(text: str) -> str | None:
    try:
        parsed: JsonValue = json.loads(text)
    except json.JSONDecodeError:
        return None
    return json.dumps(hidden_json(parsed), ensure_ascii=False, separators=(",", ":"))


def read_answer(text: str, redact: Callable[[str], str]) -> str:
    """An answer as the model reads it, with the values that name a secret hidden.

    A JSON body is written compactly once a guard prefix is off; an answer of
    JSON lines is written one to a line; any other text comes as it came. The
    whole answer is cut at :data:`ANSWER_CHARS`, after ``redact`` (the run's
    filled values) ran on all of it: a value the cut split would no longer
    match whole, and only values under a secret's name are hidden here, so a
    card number under ``pan`` would leak in part (task 639).
    """
    bare: str = text
    for guard in _GUARDS:
        if bare.startswith(guard):
            bare = bare.removeprefix(guard).lstrip()
            break
    whole: str | None = _json(bare)
    if whole is not None:
        return _cap(redact(whole))
    lines: list[str] = [line for line in bare.splitlines() if line.strip()]
    each: list[str | None] = [_json(line) for line in lines]
    if lines and all(line is not None for line in each):
        return _cap(redact("\n".join(line for line in each if line is not None)))
    return _cap(redact(hidden_text(text)))


def _cap(text: str) -> str:
    """``text``, cut at :data:`ANSWER_CHARS` with :data:`CUT` saying so."""
    if len(text) <= ANSWER_CHARS:
        return text
    room: int = ANSWER_CHARS - len(CUT)
    return f"{text[:room]}\n{CUT}"
