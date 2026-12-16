"""Pure comparison of a CLI retry's text with the text already out for its turn group.

When the CLI retries a broken stream, the new message repeats what already went out (a
fragment, the whole answer, or more). Only the part past what went out is new. A text
that departs from it (neither is a prefix of the other) is no repeat: it is a new turn
with its whole text, never spliced onto the old wording at their common prefix.
"""

from dataclasses import dataclass, field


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


@dataclass(slots=True)
class _RawText:
    """One source's cumulative text; the cursor locates it in the emitted parts."""

    parts: list[str] = field(default_factory=list)
    length: int = 0
    consumed: int = 0
    cursor_part: int = 0
    cursor_offset: int = 0
    stale: bool = False

    def append(self, chunk: str) -> None:
        self.parts.append(chunk)
        self.length += len(chunk)


class ReplyText:
    """The turn group's emitted text, accumulated chunk by chunk (task 725).

    Planning every delta against the whole text already out was quadratic.
    A source that is not stale is always a prefix of the emitted parts: a
    chunk past their end compares nothing, a chunk inside them compares
    once against the segment it overlaps. ``compared_chars`` counts that.
    """

    def __init__(self) -> None:
        self.compared_chars = 0
        self._emitted_parts: list[str] = []
        self._emitted_len = 0
        self._delta = _RawText()
        self._assistant = _RawText()

    def reset_message(self, *, keep_emitted: bool) -> None:
        self._delta = _RawText()
        self._assistant = _RawText()
        if not keep_emitted:
            self._emitted_parts = []
            self._emitted_len = 0

    def reset_assistant(self) -> None:
        self._assistant = _RawText()

    # Each add_* returns the text to send and whether it starts a new turn.
    def add_delta(self, chunk: str) -> tuple[str, bool]:
        return self._add(self._delta, self._assistant, chunk, self._delta.consumed)

    def add_assistant(self, chunk: str) -> tuple[str, bool]:
        return self._add(self._assistant, self._delta, chunk, 0)

    def add_final(self, result: str) -> tuple[str, bool]:
        emitted_text = "".join(self._emitted_parts)
        plan = plan_final_emission(emitted_text, result)
        if plan.emitted_text != emitted_text:
            self._replace_emitted(plan.emitted_text)
            self._delta.stale = True
            self._assistant.stale = True
        return plan.text, plan.starts_turn

    def _add(
        self, raw: _RawText, other: _RawText, chunk: str, full_consumed: int
    ) -> tuple[str, bool]:
        if not chunk:
            return "", False
        if raw.stale:
            return self._add_stale(raw, other, chunk, full_consumed)
        remaining = self._emitted_len - raw.length
        if remaining == 0:
            raw.append(chunk)
            self._emitted_parts.append(chunk)
            self._emitted_len += len(chunk)
            raw.consumed = raw.length
            self._cursor_end(raw)
            return chunk, False
        compare = min(len(chunk), remaining)
        segment = self._segment(raw, compare)
        if chunk[:compare] != segment:
            self.compared_chars += common_prefix_len(chunk[:compare], segment) + 1
            return self._diverge(raw, other, chunk)
        self.compared_chars += compare
        self._advance(raw, compare)
        raw.append(chunk)
        if len(chunk) <= remaining:
            return "", False
        extension = chunk[remaining:]
        self._emitted_parts.append(extension)
        self._emitted_len += len(extension)
        raw.consumed = raw.length
        self._cursor_end(raw)
        return extension, False

    def _add_stale(
        self, raw: _RawText, other: _RawText, chunk: str, full_consumed: int
    ) -> tuple[str, bool]:
        raw.append(chunk)
        raw_text = "".join(raw.parts)
        emitted_text = "".join(self._emitted_parts)
        self.compared_chars += min(len(emitted_text), len(raw_text))
        plan = plan_emission(emitted_text, raw_text, full_consumed)
        raw.consumed = plan.consumed
        if plan.emitted_text != emitted_text:
            self._replace_emitted(plan.emitted_text)
            other.stale = True
        # Incremental again only once this source prefixes what went out.
        raw.stale = not plan.emitted_text.startswith(raw_text)
        if not raw.stale:
            raw.cursor_part = 0
            raw.cursor_offset = 0
            self._advance(raw, raw.length)
        return plan.text, plan.starts_turn

    def _diverge(self, raw: _RawText, other: _RawText, chunk: str) -> tuple[str, bool]:
        raw.append(chunk)
        whole = "".join(raw.parts)
        self._emitted_parts = list(raw.parts)
        self._emitted_len = raw.length
        other.stale = True
        raw.consumed = raw.length
        self._cursor_end(raw)
        return whole, True

    def _replace_emitted(self, text: str) -> None:
        self._emitted_parts = [text] if text else []
        self._emitted_len = len(text)

    def _cursor_end(self, raw: _RawText) -> None:
        raw.cursor_part = len(self._emitted_parts)
        raw.cursor_offset = 0

    def _segment(self, raw: _RawText, count: int) -> str:
        pieces: list[str] = []
        part, offset = raw.cursor_part, raw.cursor_offset
        while count:
            text = self._emitted_parts[part]
            take = min(count, len(text) - offset)
            pieces.append(text[offset : offset + take])
            count -= take
            part += 1
            offset = 0
        return "".join(pieces)

    def _advance(self, raw: _RawText, count: int) -> None:
        while count:
            available = len(self._emitted_parts[raw.cursor_part]) - raw.cursor_offset
            if count < available:
                raw.cursor_offset += count
                return
            count -= available
            raw.cursor_part += 1
            raw.cursor_offset = 0
