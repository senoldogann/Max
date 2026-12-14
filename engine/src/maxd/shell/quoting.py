"""Shell quoting the ``shlex`` segmenter does not know (review-424-r7).

Bash's ANSI-C quote ``$'…'`` honours backslash escapes, so in
``$'\\''`` the ``\\'`` is a quote character, not the end of the span.
``shlex`` ends the span there and reads the rest of the line as one
quoted word, hiding a later ``; rm f``. ``for_shlex`` rewrites each
ANSI-C span as the plain single-quoted word bash makes of it, and
turns unquoted newlines into ``;`` (``shlex`` reads them as
whitespace), so every command on the line is its own segment. An
unclosed span is left as is: the line does not tokenize and is never
safe.
"""

import re
import shlex

_SIMPLE_ESCAPES = {
    "a": "\a",
    "b": "\b",
    "e": "\x1b",
    "E": "\x1b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
    "'": "'",
    '"': '"',
    "?": "?",
}
_ESCAPE = re.compile(r"\\(x[0-9a-fA-F]{1,2}|[0-7]{1,3}|.)", re.DOTALL)


def _ansi_c_close(line: str, start: int) -> int | None:
    """The index of the ``'`` closing an ANSI-C body that starts at
    ``start`` (just after ``$'``), or ``None`` when it never closes."""
    index = start
    while index < len(line):
        if line[index] == "\\":
            index += 2
        elif line[index] == "'":
            return index
        else:
            index += 1
    return None


def ansi_c_end(line: str, start: int) -> int:
    """The index past an ANSI-C span's closing quote, or ``len(line)``."""
    close = _ansi_c_close(line, start)
    return len(line) if close is None else close + 1


def _unescape(match: re.Match[str]) -> str:
    code = match.group(1)
    if code[0] == "x" and len(code) > 1:
        return chr(int(code[1:], 16))
    if code[0] in "01234567":
        return chr(int(code, 8) & 0xFF)
    return _SIMPLE_ESCAPES.get(code, "\\" + code)


def decode_ansi_c(body: str) -> str:
    """The word bash makes of an ANSI-C body; unknown escapes stay."""
    return _ESCAPE.sub(_unescape, body)


def for_shlex(line: str) -> str:
    """``line`` with ANSI-C spans as plain quoted words and unquoted
    newlines as ``;``; quoted text and ``\\`` escapes are copied. An
    unquoted ``#`` at a word start is a zsh comment and is dropped to
    the newline, and ``\\⏎`` (a line continuation) is dropped whole, so
    a comment's apostrophe cannot hide the next line's command and
    ``r\\⏎m f`` reads as ``rm f`` (review-531-r1)."""
    parts: list[str] = []
    in_double = False
    index = 0
    at_word_start = True
    while index < len(line):
        char = line[index]
        end = index + 1
        if char == "\\":
            if line[index : index + 2] == "\\\n":
                # zsh removes a backslash-newline; drop both.
                index = index + 2
                at_word_start = False
                continue
            end = index + 2
        elif char == "'" and not in_double:
            close = line.find("'", index + 1)
            end = len(line) if close < 0 else close + 1
        elif char == '"':
            in_double = not in_double
        elif line.startswith("$'", index) and not in_double:
            close = _ansi_c_close(line, index + 2)
            if close is not None:
                parts.append(shlex.quote(decode_ansi_c(line[index + 2 : close])))
                index = close + 1
                at_word_start = False
                continue
            end = len(line)
        elif char == "\n" and not in_double:
            parts.append(" ; ")
            index = end
            at_word_start = True
            continue
        elif char == "#" and not in_double and at_word_start:
            # zsh reads an unquoted # at a word start as a comment:
            # drop through the newline (which still becomes `` ; ``).
            newline = line.find("\n", index + 1)
            index = len(line) if newline < 0 else newline
            at_word_start = True
            continue
        parts.append(line[index:end])
        # zsh splits words on space and tab only (review-531-r2): any other
        # Unicode space is part of a word, so a `#` after it is no comment.
        at_word_start = char in " \t;|&()<>`"
        index = end
    return "".join(parts)
