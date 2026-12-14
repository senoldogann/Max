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
from dataclasses import dataclass

from maxd.shell.command_word import Embedded, unwrap
from maxd.shell.patterns import (
    ShellKind,
    find_kinds,
    git_kinds,
    is_delete,
    is_send,
    redirect_writes,
)
from maxd.shell.quoting import for_shlex
from maxd.shell.substitution import substitutions

__all__ = ["SAFE_COMMANDS", "ShellKind", "ShellVerdict", "classify_shell", "primary_kind"]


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

#: Flags turning an allowlisted reader into a writer or program runner:
#: long flags by prefix, short letters inside a cluster (``sort -ro``).
_DENIED_LONG_FLAGS: dict[str, tuple[str, ...]] = {
    "rg": ("--pre", "--pre-glob", "--search-zip", "--hostname-bin"),
    "fd": ("--exec", "--exec-batch"),
    "sort": ("--output", "--compress-program", "--files0-from"),
    "yq": ("--inplace", "--in-place", "--split-exp"),
    "tail": ("--follow",),
    "base64": ("--output",),
    "xxd": ("--revert",),
    "file": ("--compile",),
    "tree": ("--output", "--recursive"),
}
_DENIED_SHORT_FLAGS: dict[str, frozenset[str]] = {
    "rg": frozenset("z"),
    "fd": frozenset("xX"),
    "sort": frozenset("o"),
    "yq": frozenset("is"),
    "tail": frozenset("fF"),
    "base64": frozenset("o"),
    "xxd": frozenset("r"),
    "file": frozenset("C"),
    "tree": frozenset("oR"),
}

#: Most positional arguments a safe call may carry, where an extra one
#: writes a file (``xxd in out``) or sets state (``hostname name``);
#: value flags below keep their value out of the count (r4).
_MAX_POSITIONAL: dict[str, int] = {"xxd": 1, "hostname": 0, "uniq": 1}
_POSITIONAL_VALUE_FLAGS: dict[str, frozenset[str]] = {
    "uniq": frozenset({"-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"}),
    "xxd": frozenset({"-c", "-g", "-l", "-o", "-s"}),
}

#: Characters making a line more than one simple command; never safe.
_METACHARACTERS = frozenset("$\\;|&<>\n\r`(){}")

#: Segment separators, zsh stderr pipes, process substitution and
#: backticks included: ``diff <(ls) <(rm x)`` runs the ``rm`` (r4).
_SEPARATORS = frozenset(
    {";", "|", "&", "&&", "||", "(", ")", "\n", "|&", "&|", ";;", ";&", ";;&", "<(", ">(", "`"}
)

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


def _segments(command: str) -> list[list[str]] | None:
    """Segments of words split on shell separators; ``None`` when the
    line does not tokenize (nothing unreadable is ever safe)."""
    lexer = shlex.shlex(for_shlex(command), posix=True, punctuation_chars=";|&<>()`")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:
        return None
    segments: list[list[str]] = [[]]
    for word in words:
        if word in _SEPARATORS:
            segments.append([])
        else:
            segments[-1].append(word)
    return [segment for segment in segments if segment]


def _flag_denied(name: str, arguments: list[str]) -> bool:
    long_flags = _DENIED_LONG_FLAGS.get(name, ())
    short_flags = _DENIED_SHORT_FLAGS.get(name, frozenset())
    value_flags = _POSITIONAL_VALUE_FLAGS.get(name, frozenset())
    positional = 0
    flags_done = False
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        index += 1
        if flags_done or not argument.startswith("-") or argument == "-":
            positional += 1
            continue
        if argument == "--":
            flags_done = True
            continue
        if argument.startswith("--"):
            flag_name = argument.partition("=")[0]
            # getopt_long abbreviations (``sort --out=f``) refuse too:
            # either prefix direction (review-424-r4).
            if any(flag.startswith(flag_name) or flag_name.startswith(flag) for flag in long_flags):
                return True
            if flag_name in value_flags and "=" not in argument:
                index += 1  # the flag's value is not a positional
            continue
        letters = argument[1:]
        for position, letter in enumerate(letters):
            if letter in short_flags:
                return True
            if f"-{letter}" in value_flags:
                if position == len(letters) - 1:
                    index += 1  # the next word is the flag's value
                break
    limit = _MAX_POSITIONAL.get(name)
    return limit is not None and positional > limit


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
    if _flag_denied(name, arguments):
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
    segments = _segments(command)
    if segments is None:
        if re.search(r"\bosascript\b", command):
            return _verdict(frozenset({"always_ask"}))
        return ShellVerdict(
            frozenset({"run_commands"}), "A command the classification cannot read."
        )
    if _is_safe(command, segments):
        return _verdict(frozenset({"safe"}))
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
    for body in substitutions(command):  # "$(rm f)" too (review-424-r6)
        kinds |= _nested_kinds(body, depth, seen)
    kinds.discard("safe")  # safe is whole-line only (review-424-r5)
    if "refused" in kinds:
        return _verdict(frozenset({"refused"}))
    return _verdict(frozenset(kinds or {"run_commands"}))
