"""Command substitution bodies of a shell line (task 321, review-424-r6).

``shlex`` keeps a double-quoted ``"$(rm f)"`` as one word, so the
classifier never saw the ``rm``. This scanner reads the raw line,
skips single-quoted text (no substitution happens there) and returns
the body of every ``$(...)`` and backtick substitution, unquoted or
double-quoted, so each is classified as an embedded line. An unclosed
body runs to the end of the line: over-labelled, never lost.
Arithmetic ``$((...))`` is not a command; its inside is still scanned.
ANSI-C ``$'…'`` spans honour escapes, backtick bodies are unescaped as
bash does, and a body holding a here-doc runs to the end of the line,
since its text may hold the ``)`` that seems to close it (review-424-r7).
"""

import re

from maxd.shell.quoting import ansi_c_end

#: Inside backticks bash drops the backslash before these (review-424-r7).
_BACKTICK_ESCAPE = re.compile(r"\\([\\`$])")


def _skip(line: str, index: int, quote: str) -> int:
    """The index past an escape, or ``index`` when none starts there."""
    if line[index] == "\\" and quote != "'":
        return index + 2
    return index


def _closing_paren(line: str, start: int) -> int:
    """The index of the ``)`` closing a body starting at ``start``, or
    ``len(line)`` when it never closes; quoted parens do not count."""
    depth = 1
    quote = ""
    index = start
    while index < len(line):
        skipped = _skip(line, index, quote)
        if skipped != index:
            index = skipped
            continue
        char = line[index]
        if not quote and line.startswith("$'", index):
            index = ansi_c_end(line, index + 2)
            continue
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return len(line)


def _closing_backtick(line: str, start: int) -> int:
    index = start
    while index < len(line):
        if line[index] == "\\":
            index += 2
            continue
        if line[index] == "`":
            return index
        index += 1
    return len(line)


def _take(line: str, start: int, end: int, bodies: list[str]) -> int:
    """Record the body ``line[start:end]``; the index to scan on from.
    A here-doc's text is not scanned for the closing ``)``, so a body
    holding ``<<`` takes the rest of the line: over-labelled, never lost."""
    if "<<" in line[start:end]:
        end = len(line)
    body = line[start:end]
    if line[start - 1] == "`":
        body = _BACKTICK_ESCAPE.sub(r"\1", body)
    bodies.append(body)
    return end + 1


def _eval_flag(line: str, index: int) -> bool:
    """Whether the ``${(`` starting at ``index`` carries the ``e`` flag,
    which re-evaluates the expansion's result as shell code."""
    close = line.find(")", index + 3)
    if close < 0:
        return False
    return "e" in line[index + 3 : close]


def _eval_substitutions(line: str, start: int) -> list[str]:
    """Command-substitution bodies in ``line[start:]`` with single quotes
    read as ordinary characters: the ``(e)`` flag re-evaluates what was
    quoted, so ``${(e)${:-'$(rm f)'}}`` runs the ``$(rm f)``."""
    bodies: list[str] = []
    in_double = False
    index = start
    while index < len(line):
        char = line[index]
        if char == "\\":
            index += 2
        elif char == '"':
            in_double = not in_double
            index += 1
        elif line.startswith("$'", index) and not in_double:
            index = ansi_c_end(line, index + 2)
        elif line.startswith("$(", index) and not line.startswith("$((", index):
            end = _closing_paren(line, index + 2)
            index = _take(line, index + 2, end, bodies)
        elif char == "`" and not in_double:
            end = _closing_backtick(line, index + 1)
            index = _take(line, index + 1, end, bodies)
        else:
            index += 1
    return bodies


def substitutions(line: str) -> list[str]:
    """The bodies of ``line``'s command substitutions, outermost first;
    nested ones are found when each body is classified in turn."""
    bodies: list[str] = []
    in_double = False
    index = 0
    while index < len(line):
        char = line[index]
        if char == "\\":
            index += 2
        elif char == "'" and not in_double:
            end = line.find("'", index + 1)
            index = len(line) if end < 0 else end + 1
        elif char == '"':
            in_double = not in_double
            index += 1
        elif line.startswith("$'", index) and not in_double:
            index = ansi_c_end(line, index + 2)
        elif line.startswith("${(", index) and _eval_flag(line, index):
            # zsh's (e) flag re-evaluates the expansion, so single
            # quotes inside are shell syntax again: scan the rest of the
            # line for substitutions with quotes re-opened (review-531-r1).
            bodies.extend(_eval_substitutions(line, index))
            break
        elif line.startswith("$(", index) and not line.startswith("$((", index):
            end = _closing_paren(line, index + 2)
            index = _take(line, index + 2, end, bodies)
        elif char == "`":
            end = _closing_backtick(line, index + 1)
            index = _take(line, index + 1, end, bodies)
        else:
            index += 1
    return bodies
