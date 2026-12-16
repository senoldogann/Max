"""The address rows of a ``web_fetch`` approval card (task 358).

The called server reads the whole address, path and query included, so
the card shows it whole: the host row comes first in the presentation,
then these rows carry the address itself, however long it is.
"""

import unicodedata

from maxd.approvals.card_fit import EXCERPT_LIMIT
from maxd.approvals.types import ApprovalDetail
from maxd.hidden_text import is_hidden_character


def _visible_address(url: str) -> str:
    """The address with every invisible character percent-encoded.

    A blank, a control or format character, or a hidden character (a
    variation selector spelling a payload after an emoji) would be
    dropped or collapsed by the cleaning every stored card row gets,
    so the owner would approve a different address than the server
    reads. Percent-encoding shows each one; visible text is unchanged.
    """
    shown: list[str] = []
    for char in url:
        if char.isspace() or unicodedata.category(char)[0] == "C" or is_hidden_character(char):
            try:
                shown.append("".join(f"%{byte:02X}" for byte in char.encode("utf-8")))
            except UnicodeEncodeError:  # a lone surrogate has no UTF-8 form
                shown.append(f"\\u{ord(char):04x}")
        else:
            shown.append(char)
    return "".join(shown)


def address_rows(url: str) -> tuple[ApprovalDetail, ...]:
    """The whole address, in rows a stored card reads back uncut.

    One row holds ``EXCERPT_LIMIT`` characters (the read-back cuts at
    300), so a long address continues on the next rows; joining the
    rows gives the address back character for character.
    """
    address = _visible_address(url)
    chunks = [
        address[start : start + EXCERPT_LIMIT] for start in range(0, len(address), EXCERPT_LIMIT)
    ]
    return tuple(
        ApprovalDetail("Address" if index == 0 else "Address (continued)", chunk)
        for index, chunk in enumerate(chunks)
    )
