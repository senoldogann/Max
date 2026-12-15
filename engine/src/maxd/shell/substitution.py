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

from maxd.shell.quoting import ansi_c_end, comment_views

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


_DELIMITED_FLAGS = frozenset("jslrgIZ_")
_PAIRED_DELIMITERS = {"(": ")", "[": "]", "{": "}", "<": ">"}


def _flag_argument_end(line: str, start: int) -> int | None:
    """Skip one zsh flag argument, including a paired or escaped delimiter."""
    opening = line[start]
    closing = _PAIRED_DELIMITERS.get(opening, opening)
    depth = 1
    index = start + 1
    while index < len(line):
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char == closing:
            depth -= 1
            if depth == 0:
                return index + 1
        elif opening != closing and char == opening:
            depth += 1
        index += 1
    return None


def _eval_flag(line: str, index: int) -> bool:
    """Evaluation and prompt flags are opaque; argument text is not a flag.

    The zsh delimiter can itself be ``)``, so don't take the first closing
    paren as the end when it belongs to a flag's argument. Padding flags
    accept up to two extra arguments with the same delimiter.
    """
    index += 3
    while index < len(line):
        flag = line[index]
        if flag == ")":
            return False
        if flag in "e%":
            return True
        index += 1
        if flag in _DELIMITED_FLAGS:
            if index >= len(line):
                return True
            opening = line[index]
            end = _flag_argument_end(line, index)
            if end is None:
                return True
            index = end
            if flag in "lr":
                for _ in range(2):
                    if line[index : index + 1] != opening:
                        break
                    end = _flag_argument_end(line, index)
                    if end is None:
                        return True
                    index = end
        elif flag not in "@0-" and not (flag.isascii() and flag.isalpha()):
            return True
    return True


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


_QUALIFIER_START_BREAKS = frozenset(" \t\n;|&(<>`=[")
_QUALIFIER_END_BREAKS = frozenset(" \t\n;|&) <>`")
_QUALIFIER_PREFIX = frozenset("^-/@=.%NnoODdLlaAmMtcCUWSrwxRXsSFGgY\\")


def _is_code_qualifier(line: str, index: int) -> bool:
    """Recognize common executable qualifiers at the end of a word.

    Array assignments and subscripts aren't glob qualifiers. Literal
    grouping such as ``(first|second)`` is not a qualifier either.
    """
    if index == 0 or line[index - 1] in _QUALIFIER_START_BREAKS:
        return False
    marker = index + (3 if line.startswith("(#q", index) else 1)
    while marker < len(line) and line[marker] in _QUALIFIER_PREFIX:
        marker += 1
    if marker + 1 >= len(line):
        return False
    flag, following = line[marker], line[marker + 1]
    if flag == "+":
        if not (following.isalpha() or following == "_"):
            return False
    elif flag != "e" or following.isalnum() or following in " \t\n|)":
        return False
    end = _closing_paren(line, index + 1)
    return end < len(line) and (end + 1 == len(line) or line[end + 1] in _QUALIFIER_END_BREAKS)


def scan_expansions(line: str) -> ShellExpansions:
    """Recognize embedded commands and require review for opaque evaluation.

    Command and backtick substitutions still get their specific labels.
    Dynamic expansions can depend on runtime values, so their effect
    cannot be inferred just from the embedded text.
    """
    views = [_scan_view(view) for view in comment_views(line)]
    bodies = list(dict.fromkeys(body for view in views for body in view.bodies))
    return ShellExpansions(bodies, any(view.opaque_evaluation for view in views))


def _scan_view(line: str) -> ShellExpansions:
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
            opaque = opaque or (char == "(" and not in_double and _is_code_qualifier(line, index))
            index += 1
    return ShellExpansions(bodies, opaque)


def substitutions(line: str) -> list[str]:
    """The outermost command bodies, for the grammar tests."""
    return scan_expansions(line).bodies
