"""Pure comparison of a CLI retry's text with the text already out for its turn group.

When the CLI retries a broken stream, the new message repeats what already went out (a
fragment, the whole answer, or more). Only the part past what went out is new. A text
that departs from it (neither is a prefix of the other) is no repeat: it is a new turn
with its whole text, never spliced onto the old wording at their common prefix.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Emission:
    """What one text sends, compared with the turn group's emitted text.

    ``text`` is the part to send (empty for nothing); ``starts_turn`` marks a text that
    departs from what went out; ``emitted_text`` is the turn group's emitted text after
    it; ``consumed`` is how many characters of the compared text have now gone out.
    """

    text: str
    starts_turn: bool
    emitted_text: str
    consumed: int


def common_prefix_len(first: str, second: str) -> int:
    """How many leading characters the two texts share."""
    length = 0
    for left, right in zip(first, second, strict=False):
        if left != right:
            break
        length += 1
    return length


def plan_emission(emitted_text: str, raw: str, emitted: int) -> Emission:
    """The part of ``raw`` not already out, given ``emitted`` characters of it already sent.

    A ``raw`` that repeats or is shorter than ``emitted_text`` sends nothing; one that
    extends it sends only the extension; one that departs from it sends its whole text
    as a new turn and becomes the turn group's emitted text.
    """
    shared = common_prefix_len(emitted_text, raw)
    if shared < len(emitted_text) and shared < len(raw):
        return Emission(text=raw, starts_turn=True, emitted_text=raw, consumed=len(raw))
    start = max(shared, emitted)
    if start >= len(raw):
        return Emission(text="", starts_turn=False, emitted_text=emitted_text, consumed=emitted)
    text = raw[start:]
    return Emission(
        text=text, starts_turn=False, emitted_text=emitted_text + text, consumed=len(raw)
    )


def plan_final_emission(emitted_text: str, result: str) -> Emission:
    """``plan_emission`` for the confirmed final answer (the ``result`` line).

    Deltas are transient: a retry's text that is still shorter than what went out may yet
    grow, so ``plan_emission`` sends nothing for it. The final answer no longer grows. The
    line may trim the whitespace the deltas streamed, so texts compare by their bodies: an
    equal body, or a blank ``result``, sends nothing; a body shorter than what went out
    means the earlier text was a partial the CLI took back, and the answer starts a new
    turn with its own body, never the partial's leading whitespace. Anything else is an
    extension or a departure, planned as a delta would be.
    """
    body = result.strip()
    emitted_body = emitted_text.strip()
    if not body or body == emitted_body:
        return Emission(text="", starts_turn=False, emitted_text=emitted_text, consumed=0)
    if emitted_body.startswith(body):
        return Emission(text=body, starts_turn=True, emitted_text=body, consumed=len(body))
    return plan_emission(emitted_text, align_leading_whitespace(emitted_text, result), 0)


def align_leading_whitespace(emitted_text: str, raw: str) -> str:
    """``raw`` with the leading whitespace of ``emitted_text`` when only that sets them apart.

    The ``result`` line may trim the answer the deltas streamed. When, past their leading
    whitespace, one text is a prefix of the other, ``raw`` takes the streamed leading
    whitespace so it compares as the repeat or extension it is. Otherwise, or when nothing
    went out yet, ``raw`` is returned as is.
    """
    if not emitted_text:
        return raw
    emitted_body = emitted_text.lstrip()
    raw_body = raw.lstrip()
    if not (emitted_body.startswith(raw_body) or raw_body.startswith(emitted_body)):
        return raw
    return emitted_text[: len(emitted_text) - len(emitted_body)] + raw_body
