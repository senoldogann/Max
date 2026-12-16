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


_WORD_BREAK = frozenset(" \t\n;|&()<>`")


def without_comments(line: str) -> str:
    """Drop unquoted zsh comments while retaining newlines and arithmetic.

    Only ASCII space and tab separate words. A hash within arithmetic is
    syntax, and quoted or escaped text is left alone. Both the segment
    lexer and the substitution scanner use the same preprocessing.
    """
    if "#" not in line:
        return line
    parts: list[str] = []
    index = 0
    in_double = False
    word_start = True
    arithmetic = 0
    while index < len(line):
        char = line[index]
        end = index + 1
        if char == "\\":
            end = min(index + 2, len(line))
            if line[index:end] == "\\\n":
                parts.append(line[index:end])
                index = end
                continue
        elif not in_double and line.startswith("$'", index):
            end = ansi_c_end(line, index + 2)
        elif char == "'" and not in_double:
            close = line.find("'", index + 1)
            end = len(line) if close < 0 else close + 1
        elif char == '"':
            in_double = not in_double
        elif not in_double and line.startswith(("$((", "(("), index):
            arithmetic += 2
            end = index + (3 if char == "$" else 2)
        elif not in_double and arithmetic and char in "()":
            arithmetic += 1 if char == "(" else -1
        elif char == "#" and not in_double and not arithmetic and word_start:
            newline = line.find("\n", index + 1)
            index = len(line) if newline < 0 else newline
            continue
        parts.append(line[index:end])
        word_start = char in _WORD_BREAK and end == index + 1
        index = end
    return "".join(parts)


def comment_views(line: str) -> tuple[str, ...]:
    """The original line and its normalized view, without duplicates."""
    stripped = without_comments(line)
    return (line,) if stripped == line else (line, stripped)


def for_shlex(line: str) -> str:
    """The normalized view of a line, as shlex can read it."""
    return format_for_shlex(without_comments(line))


def format_for_shlex(line: str) -> str:
    """``line`` with ANSI-C spans as plain quoted words and unquoted
    newlines as ``;``; quoted text and escapes are copied.
    Discard backslash-newline continuations so a continued word retains
    its command name. The caller chooses the comment view."""
    parts: list[str] = []
    in_double = False
    index = 0
    while index < len(line):
        char = line[index]
        end = index + 1
        if char == "\\":
            if line[index : index + 2] == "\\\n":
                # zsh removes a backslash-newline; drop both.
                index = index + 2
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
                continue
            end = len(line)
        elif char == "\n" and not in_double:
            parts.append(" ; ")
            index = end
            continue
        parts.append(line[index:end])
        index = end
    return "".join(parts)
