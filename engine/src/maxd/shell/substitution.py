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
from dataclasses import dataclass

from maxd.shell.quoting import ansi_c_end, without_comments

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
    """Whether the flag group can cause opaque runtime evaluation.

    Alphabetic flags without evaluation can be read locally. Punctuation
    (including prompt escapes and flags with their own delimiters) is
    opaque; in this case the first right paren need not end the flag group.
    """
    close = line.find(")", index + 3)
    if close < 0:
        return True
    flags = line[index + 3 : close]
    return "e" in flags or not (flags.isascii() and flags.isalpha())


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


@dataclass(frozen=True, slots=True)
class ShellExpansions:
    bodies: list[str]
    opaque_evaluation: bool


def _is_code_qualifier(line: str, index: int) -> bool:
    """An executable zsh glob qualifier following a pattern word."""
    return (
        index > 0
        and line[index - 1] not in " \t\n;|&()<>`"
        and line.startswith(("(e", "(+"), index)
    )


def scan_expansions(line: str) -> ShellExpansions:
    """Recognize embedded commands and require review for opaque evaluation.

    Command and backtick substitutions still get their specific labels.
    Dynamic expansions can depend on runtime values, so their effect
    cannot be inferred just from the embedded text.
    """
    line = without_comments(line)
    bodies: list[str] = []
    opaque = False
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
            opaque = True
            bodies.extend(_eval_substitutions(line, index))
            break
        elif line.startswith("$(", index) and not line.startswith("$((", index):
            end = _closing_paren(line, index + 2)
            index = _take(line, index + 2, end, bodies)
        elif char == "`":
            end = _closing_backtick(line, index + 1)
            index = _take(line, index + 1, end, bodies)
        else:
            opaque = opaque or (not in_double and _is_code_qualifier(line, index))
            index += 1
    return ShellExpansions(bodies, opaque)


def substitutions(line: str) -> list[str]:
    """The outermost command bodies, for the grammar tests."""
    return scan_expansions(line).bodies
