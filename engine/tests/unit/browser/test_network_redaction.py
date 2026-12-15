"""A filled secret is redacted before a background call's answer or address is cut or matched.

Found in the fourth review of PR #565 (task 639): ``read_answer`` cut an XHR
answer at ``ANSWER_CHARS`` and the tool registry redacted it only afterwards,
so a filled card number across the cut no longer matched whole and its start
reached the model. Only values under a secret's name are hidden, so a card
under ``pan`` was not. ``call_lines`` matched the needle on the address before
the run's redaction, so a value a GET submit put in a URL could be read one
needle at a time from which calls were listed.
"""

import asyncio
import json
from collections import deque
from typing import cast

from playwright.async_api import Response

from maxd.browser.view.readers import render_calls
from maxd.browser.watch.network import (
    ANSWER_CHARS,
    CUT,
    Fetched,
    answer_text,
    call_lines,
    note_response,
    read_answer,
)
from maxd.vault.redaction import REDACTED, redact_text

_CARD = "4929123456781234"
_MIN_LEAK = 4


def _redact(text: str) -> str:
    return redact_text(text, (_CARD,))


def _leaked_part(text: str) -> str:
    """The longest start of the card (``_MIN_LEAK`` digits or more) left in ``text``."""
    digits = "".join(char for char in text if char.isdigit())
    for size in range(len(_CARD), _MIN_LEAK - 1, -1):
        if _CARD[:size] in text or _CARD[:size] in digits:
            return _CARD[:size]
    return ""


def _across_the_cut() -> str:
    """A JSON answer whose ``pan`` value starts six characters before the cut."""
    room = ANSWER_CHARS - len(CUT)
    head = '{"pad":"'
    middle = '","pan":"'
    pad = "x" * (room - 6 - len(head) - len(middle))
    body = f'{head}{pad}{middle}{_CARD}","more":"{"y" * 50}"}}'
    assert json.dumps(json.loads(body), separators=(",", ":")).index(_CARD) == room - 6
    return body


class _Request:
    resource_type = "xhr"
    method = "GET"


class _Response:
    """A Playwright response, as far as the reader looks at it."""

    def __init__(self, url: str, body: bytes) -> None:
        self.url = url
        self.status = 200
        self.request = _Request()
        self.headers = {"content-type": "application/json", "content-length": str(len(body))}
        self._body = body

    async def body(self) -> bytes:
        return self._body


def _kept(url: str, body: bytes = b"{}") -> deque[Fetched]:
    kept: deque[Fetched] = deque(maxlen=50)
    note_response(kept, cast(Response, _Response(url, body)))
    return kept


def test_a_card_across_the_answer_cut_leaves_no_part_of_itself() -> None:
    answer = read_answer(_across_the_cut(), _redact)
    shown = _redact(answer)  # the registry redacts the result again
    assert shown.endswith(CUT)
    assert _leaked_part(shown) == ""
    assert '"pan":"[redac' in shown  # the mark, not the card, meets the cut


def test_a_read_call_redacts_its_answer_before_the_cut() -> None:
    kept = _kept("https://shop.example/api/pay", _across_the_cut().encode())
    answer = asyncio.run(answer_text(kept[0], _redact))
    assert _leaked_part(_redact(answer)) == ""


def test_a_card_in_plain_text_across_the_cut_leaves_no_part_of_itself() -> None:
    text = "z" * (ANSWER_CHARS - len(CUT) - 6) + _CARD + " tail"
    assert _leaked_part(_redact(read_answer(text, _redact))) == ""


def test_a_needle_cannot_read_a_filled_value_from_an_address() -> None:
    kept = _kept(f"https://shop.example/api/lookup?pan={_CARD}")
    assert call_lines(kept, _CARD[:6], 10, _redact) == []
    assert call_lines(kept, _CARD, 10, _redact) == []
    (line,) = call_lines(kept, "lookup", 10, _redact)
    assert _leaked_part(line) == ""
    assert REDACTED in line


def test_the_call_list_redacts_each_address() -> None:
    call = _kept(f"https://shop.example/api/lookup?pan={_CARD}")[0]
    text = render_calls("https://shop.example/", [call], "4929", 10, "n0nce", _redact)
    assert "no XHR or fetch calls" in text
