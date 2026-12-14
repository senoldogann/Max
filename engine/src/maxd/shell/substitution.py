"""Command substitution bodies of a shell line (task 321, review-424-r6).

``shlex`` keeps a double-quoted ``"$(rm f)"`` as one word, so the
classifier never saw the ``rm``. This scanner reads the raw line,
skips single-quoted text (no substitution happens there) and returns
the body of every ``$(...)`` and backtick substitution, unquoted or
double-quoted, so each is classified as an embedded line. An unclosed
body runs to the end of the line: over-labelled, never lost.
Arithmetic ``$((...))`` is not a command; its inside is still scanned.
"""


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
        elif line.startswith("$(", index) and not line.startswith("$((", index):
            end = _closing_paren(line, index + 2)
            bodies.append(line[index + 2 : end])
            index = end + 1
        elif char == "`":
            end = _closing_backtick(line, index + 1)
            bodies.append(line[index + 1 : end])
            index = end + 1
        else:
            index += 1
    return bodies
