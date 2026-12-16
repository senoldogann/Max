"""Classify one shell command for the approval gate (task 321).

Pure policy, ported in spirit from Dot's safe-command list
(github.com/senoldogann/Dot at f220a1e, ``policy/shell.py``) and trimmed
to ``docs/architecture/hands.md``: Dot's 5,230-line parser is not ported.
The boundary is taint plus the sandbox profile; this classification only
labels the approval card and decides whether a command may run without
asking, so anything it cannot read as one simple allowlisted command asks.

Kinds: ``safe`` (one allowlisted command, no metacharacters, no denied
flag; runs without asking only in a clean chat), ``run_commands``
(everything else), ``delete``/``send`` (destructive writes and network
senders, mapped to those categories), ``always_ask`` (``osascript``) and
``refused`` (an empty command, and ``sudo`` by a raw ``\\bsudo\\b`` sweep
over the whole line, so ``$'...'`` or a quoted ``$()`` cannot hide it;
over-refusing ``echo sudo`` is the accepted cost, review-424-r5). A line
carries the union of its segments' kinds (r4), and an embedded line
(``sh -c``, ``env -S``, ``script -c``, ``eval``, ``find -exec``, a git
``!`` alias) is classified as a full line and unioned in, never
flattened (r5). ``safe`` is whole-line only: a nested ``ls`` contributes
no kind, so its wrapper still asks.
"""

import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass

from maxd.shell.command_word import Embedded, unwrap
from maxd.shell.flags import flag_denied
from maxd.shell.patterns import (
    ShellKind,
    find_kinds,
    git_kinds,
    is_delete,
    is_send,
    redirect_writes,
)
from maxd.shell.quoting import comment_views, for_shlex, format_for_shlex
from maxd.shell.substitution import scan_expansions

__all__ = [
    "SAFE_COMMANDS",
    "ShellKind",
    "ShellVerdict",
    "classify_shell",
    "primary_kind",
    "segment_words",
]


@dataclass(frozen=True, slots=True)
class ShellVerdict:
    """The union of kinds one line carries, and the card's reason."""

    kinds: frozenset[ShellKind]
    reason: str

    @property
    def kind(self) -> ShellKind:
        """The primary kind: the most specific of the union."""
        primary = primary_kind(self.kinds)
        return primary if primary is not None else "run_commands"


#: Read-only commands that may run without asking, trimmed from Dot's
#: list: no ``awk``/``less``/``more``/``printenv``, no ``open``/``say``,
#: no state-mutating builtins, no ``ps``, no ``sysctl``.
SAFE_COMMANDS: frozenset[str] = frozenset(
    {
        "ls",
        "cat",
        "head",
        "tail",
        "wc",
        "sort",
        "uniq",
        "cut",
        "tr",
        "grep",
        "egrep",
        "fgrep",
        "rg",
        "fd",
        "pwd",
        "echo",
        "printf",
        "date",
        "which",
        "whereis",
        "type",
        "whoami",
        "id",
        "uname",
        "sw_vers",
        "hostname",
        "df",
        "du",
        "pgrep",
        "stat",
        "file",
        "diff",
        "cmp",
        "basename",
        "dirname",
        "realpath",
        "readlink",
        "true",
        "false",
        "test",
        "[",
        "[[",
        "sleep",
        "seq",
        "jq",
        "yq",
        "column",
        "nl",
        "tac",
        "rev",
        "md5",
        "shasum",
        "sha256sum",
        "lsof",
        "uptime",
        "vm_stat",
        "ioreg",
        "system_profiler",
        "mdfind",
        "mdls",
        "xxd",
        "hexdump",
        "strings",
        "od",
        "base64",
        "tree",
    }
)

#: Characters making a line more than one simple command; never safe.
_METACHARACTERS = frozenset("$\\;|&<>\n\r`(){}")

#: Segment separators, zsh stderr pipes, process substitution and
#: backticks included: ``diff <(ls) <(rm x)`` runs the ``rm`` (r4).
#: ``always`` splits ``{ ls } always { rm f }`` so the always-block's
#: command keeps its label (review-531-r1).
_SEPARATORS = frozenset(
    {
        ";",
        "|",
        "&",
        "&&",
        "||",
        "(",
        ")",
        "\n",
        "|&",
        "&|",
        ";;",
        ";&",
        ";;&",
        "<(",
        ">(",
        "`",
        "always",
    }
)

#: Characters shlex may merge when a group immediately follows an operator.
_GROUP_PUNCTUATION = frozenset(";|&()")

#: Primary-kind precedence: most specific card summary first (r4).
_PRIMARY_ORDER: tuple[ShellKind, ...] = (
    "refused",
    "delete",
    "send",
    "always_ask",
    "run_commands",
    "safe",
)
_REASONS: dict[ShellKind, str] = {
    "refused": "sudo is refused; the owner runs it.",
    "delete": "This deletes or overwrites files.",
    "send": "This sends data over the network.",
    "always_ask": "osascript always asks.",
    "run_commands": "A command outside the read-only allowlist.",
    "safe": "A simple read-only command.",
}


def primary_kind(kinds: frozenset[ShellKind]) -> ShellKind | None:
    """The most specific kind in a union, for the card's summary."""
    for kind in _PRIMARY_ORDER:
        if kind in kinds:
            return kind
    return None


def _verdict(kinds: frozenset[ShellKind]) -> ShellVerdict:
    reason = " ".join(_REASONS[kind] for kind in _PRIMARY_ORDER if kind in kinds)
    return ShellVerdict(kinds, reason)


def _words(line: str) -> list[str] | None:
    lexer = shlex.shlex(line, posix=True, punctuation_chars=";|&<>()`")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return None


def _legacy_separator(word: str) -> bool:
    return word in _SEPARATORS


def _operator_run(word: str) -> bool:
    return _legacy_separator(word) or (bool(word) and _GROUP_PUNCTUATION.issuperset(word))


def _split_words(words: list[str], is_separator: Callable[[str], bool]) -> list[list[str]]:
    segments: list[list[str]] = [[]]
    for word in words:
        if is_separator(word):
            segments.append([])
        else:
            segments[-1].append(word)
    return [segment for segment in segments if segment]


def segment_words(command: str) -> list[list[str]] | None:
    """Return the normalized groups, or None when tokenization fails."""
    words = _words(for_shlex(command))
    return None if words is None else _split_words(words, _operator_run)


def _segment_views(command: str) -> list[list[list[str]] | None]:
    views: list[list[list[str]] | None] = []
    for line in comment_views(command):
        words = _words(format_for_shlex(line))
        if words is None:
            views.append(None)
            continue
        # shlex has removed quoting. Preserve the legacy view rather than
        # letting a possible quoted punctuation argument erase a label.
        for rule in (_legacy_separator, _operator_run):
            segments = _split_words(words, rule)
            if segments not in views:
                views.append(segments)
    return views


def _is_safe_segment(words: list[str]) -> bool:
    """Whether one segment alone is a simple allowlisted command. The
    program must be a bare name (``/bin/ls`` could be any binary), and
    a safe segment in a longer line contributes no kind (r4)."""
    if not words or words[0] not in SAFE_COMMANDS:
        return False
    if any(not _METACHARACTERS.isdisjoint(word) for word in words):
        return False
    name, arguments = words[0], words[1:]
    if any(any(char in argument for char in "*?[") for argument in arguments):
        # A glob can expand to a name like ``-o`` that reads as an
        # option and writes a victim (review-424).
        return False
    if flag_denied(name, arguments):
        return False
    if name == "date" and any(argument[:1].isdigit() for argument in arguments):
        # ``date MMDDhhmm`` sets the clock; a format starts with ``+``.
        return False
    if name == "sleep":
        # A safe sleep ends inside the synchronous cap; a longer one is
        # background work and asks like any other command.
        return all(
            not argument.replace(".", "", 1).isdigit() or float(argument) <= 100
            for argument in arguments
        )
    return True


def _is_safe(command: str, segments: list[list[str]]) -> bool:
    """Whether the line is one simple allowlisted command."""
    return (
        len(segments) == 1 and _METACHARACTERS.isdisjoint(command) and _is_safe_segment(segments[0])
    )


#: Embedded-line nesting cap; with the seen guard it bounds recursion
#: from a crafted ``eval``/alias chain (review-424-r5).
_MAX_NESTING = 16


def _nested_kinds(line: str, depth: int, seen: frozenset[str]) -> frozenset[ShellKind]:
    """Kinds of an embedded line, ``safe`` stripped (whole-line only,
    so a nested ``ls`` contributes nothing and its wrapper asks). A
    line seen on this path, or nesting past the cap, asks unread."""
    if not line.strip():
        return frozenset()
    if depth >= _MAX_NESTING or line in seen:
        return frozenset({"run_commands"})
    kinds = _classify(line, depth + 1, seen | {line}).kinds
    return kinds - {"safe"}


def _embedded_kinds(embedded: Embedded, depth: int, seen: frozenset[str]) -> frozenset[ShellKind]:
    line = embedded.line
    if embedded.rest:
        joined = " ".join(embedded.rest)  # raw: over-refuse, never leak
        line = f"{line} {joined}" if line.strip() else joined
    return _nested_kinds(line, depth, seen)


def _segment_kinds(segment: list[str], depth: int, seen: frozenset[str]) -> set[ShellKind]:
    """The kinds one segment carries; empty for a safe or empty segment."""
    name, arguments, embedded = unwrap(segment)
    if name == "sudo":
        return {"refused"}
    kinds: set[ShellKind] = set()
    if name == "osascript":
        kinds.add("always_ask")
    if is_delete(name, arguments):
        kinds.add("delete")
    if is_send(name, arguments):
        kinds.add("send")
    if embedded is not None:
        kinds |= _embedded_kinds(embedded, depth, seen)
    if name == "git":
        kinds |= git_kinds(arguments, lambda line: _nested_kinds(line, depth, seen))
    if name == "find":
        kinds |= find_kinds(arguments, lambda line: _nested_kinds(line, depth, seen))
    if redirect_writes(segment):
        kinds.add("delete")
        if not kinds - {"delete"} and name not in SAFE_COMMANDS and name[:1].isalnum():
            # ``python3 evil.py > f`` runs a command and overwrites;
            # ``echo hi > f`` only overwrites (review-424-r4).
            kinds.add("run_commands")
    if kinds or not name or _is_safe_segment(segment):
        return kinds
    return {"run_commands"}


def classify_shell(command: str) -> ShellVerdict:
    """The gate kinds of one command line, with the reason the card reads.

    A line carries the union of its segments' kinds (review-424-r4):
    ``rm x; python3 evil.py`` is delete and run_commands, so a Delete
    Allow cannot wave the second command through and a Delete Block
    still blocks the line. Embedded lines union in the same way
    (review-424-r5). ``refused`` stands alone: the gate refuses the
    whole line before anything runs.
    """
    return _classify(command, 0, frozenset())


def _classify(command: str, depth: int, seen: frozenset[str]) -> ShellVerdict:
    if not command.strip():
        return ShellVerdict(frozenset({"refused"}), "The command is empty.")
    if re.search(r"\bsudo\b", command):
        # Raw sweep (r5): unreadable quoting cannot hide sudo.
        return _verdict(frozenset({"refused"}))
    views = _segment_views(command)
    if all(view is not None and _is_safe(command, view) for view in views):
        return _verdict(frozenset({"safe"}))
    kinds: set[ShellKind] = set()
    for view in views:
        if view is None:
            kinds.add("run_commands")
            if re.search(r"\bosascript\b", command):
                kinds.add("always_ask")
        else:
            kinds |= _segment_labels(view, depth, seen)
    expansions = scan_expansions(command)
    for body in expansions.bodies:
        kinds |= _nested_kinds(body, depth, seen)
    if expansions.opaque_evaluation:
        kinds.update(("delete", "send", "run_commands"))
    kinds.discard("safe")  # safe is whole-line only (review-424-r5)
    if "refused" in kinds:
        return _verdict(frozenset({"refused"}))
    return _verdict(frozenset(kinds or {"run_commands"}))


def _segment_labels(segments: list[list[str]], depth: int, seen: frozenset[str]) -> set[ShellKind]:
    kinds: set[ShellKind] = set()
    find_open = False
    for segment in segments:
        # ``find -exec echo {} \; -delete``: the escaped terminator
        # splits segments, so a following find primary still belongs
        # to the find call (review-424-r5).
        if find_open and segment[0].startswith("-"):
            kinds |= find_kinds(segment, lambda line: _nested_kinds(line, depth, seen))
        else:
            kinds |= _segment_kinds(segment, depth, seen)
        name, arguments, _embedded = unwrap(segment)
        find_open = (name == "find" or (find_open and segment[0].startswith("-"))) and any(
            word in arguments or word in segment for word in ("-exec", "-execdir", "-ok", "-okdir")
        )
    return kinds
