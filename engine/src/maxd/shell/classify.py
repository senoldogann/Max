"""Classify one shell command for the approval gate (task 321).

Pure policy, ported in spirit from Dot's safe-command list
(github.com/senoldogann/Dot at f220a1e, ``policy/shell.py``) and trimmed
to ``docs/architecture/hands.md``: Dot's 5,230-line parser is not ported.
The boundary is taint plus the sandbox profile; this classification only
labels the approval card and decides whether a command may run without
asking. It is therefore conservative in one direction only: anything it
cannot read as a single simple allowlisted command asks.

Kinds:

- ``safe``: one simple command from the allowlist, no shell metacharacters
  (``$ \\ ; | & < >``, backtick, parentheses, newline), no denied flag.
  Runs without asking in a clean chat; in a tainted chat every command
  asks, safe ones included (lead decision on task 321), and the sandbox
  denies the network.
- ``run_commands``: everything else. The ``run_commands`` permission
  category is task 320; until it lands the gate interim-maps this kind
  (see ``maxd.agent.tools.approval_gate``).
- ``delete`` / ``send``: delete patterns (destructive writes included:
  ``truncate``, ``sed -i``, ``git reset --hard``, a redirect into a
  file) and network senders, mapped to the existing categories of
  those names. A line carries the union of its segments' kinds
  (review-424-r4), so one kind's Allow cannot wave another through.
- ``always_ask``: ``osascript``, which can drive other apps; it asks in
  every mode.
- ``refused``: ``sudo`` (the owner runs it) and an empty command. Refused
  before the gate, so no approval can allow it.
"""

import re
import shlex
from dataclasses import dataclass

from maxd.shell.command_word import command_word as _command_word
from maxd.shell.patterns import ShellKind, git_kinds, is_delete, is_send, redirect_writes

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


#: Read-only commands that may run without asking. Trimmed from Dot's
#: ``_SAFE_COMMANDS``: no ``awk``, ``less``, ``more`` or ``printenv``
#: (hands.md), no ``open``/``say``/``afplay`` (they act on the Mac), no
#: shell builtins that mutate shell state, no ``ps`` (macOS starts no
#: root program inside the sandbox) and no ``sysctl`` (it writes with a
#: value argument).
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

#: Flags that turn an allowlisted reader into a writer or a program
#: runner, per command: long flags by prefix (``--pre`` also refuses
#: ``--pre=...``) and short-flag letters, read inside a cluster
#: (``sort -ro out`` carries ``o``).
_DENIED_LONG_FLAGS: dict[str, tuple[str, ...]] = {
    "rg": ("--pre", "--pre-glob", "--search-zip", "--hostname-bin"),
    "fd": ("--exec", "--exec-batch"),
    "sort": ("--output", "--compress-program", "--files0-from"),
    "yq": ("--inplace",),
    "tail": ("--follow",),
    "base64": ("--output",),
    "xxd": ("--revert",),
    "file": ("--compile",),
    "tree": ("--output",),
}
_DENIED_SHORT_FLAGS: dict[str, frozenset[str]] = {
    "rg": frozenset("z"),
    "fd": frozenset("xX"),
    "sort": frozenset("o"),
    "yq": frozenset("i"),
    "tail": frozenset("fF"),
    "base64": frozenset("o"),
    "xxd": frozenset("r"),
    "file": frozenset("C"),
    "tree": frozenset("o"),
}

#: Allowlisted commands whose extra positional argument writes a file
#: (``xxd in out``, ``uniq in out``) or sets state (``hostname name``):
#: the most positional arguments a safe call may carry.
_MAX_POSITIONAL: dict[str, int] = {"xxd": 1, "hostname": 0, "uniq": 1}
#: Flags taking a value, for the positional count above: ``uniq -f 2 in``
#: carries one positional, not two (review-424-r4).
_POSITIONAL_VALUE_FLAGS: dict[str, frozenset[str]] = {
    "uniq": frozenset({"-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"}),
    "xxd": frozenset({"-c", "-g", "-l", "-o", "-s"}),
}

#: Characters that make a line more than one simple command, or expand
#: something the classification cannot read. A line holding any of them
#: is never ``safe``.
_METACHARACTERS = frozenset("$\\;|&<>\n\r`(){}")

#: Segment separators, the zsh stderr pipes and process substitution
#: included: ``ls |& rm x`` and ``diff <(ls) <(rm x)`` run the ``rm``
#: (review-424-r4). Backticks separate too, so a command substitution
#: classifies as what it runs; quoted backticks stay one word.
_SEPARATORS = frozenset(
    {";", "|", "&", "&&", "||", "(", ")", "\n", "|&", "&|", ";;", ";&", ";;&", "<(", ">(", "`"}
)

#: Primary-kind precedence when a line carries several kinds: the most
#: specific card summary first (review-424-r4).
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
    """The command's segments of words, split on shell separators.

    ``None`` when the line does not tokenize (an unbalanced quote): the
    caller falls back to a raw scan for the refused and always-ask
    names, and nothing unreadable is ever safe.
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";|&<>()`")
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
            # getopt_long accepts abbreviations: ``sort --out=f`` and
            # ``sort --compress-prog=cat`` are the denied flags spelled
            # short (review-424-r4). Either prefix direction refuses.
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
    """Whether one segment alone is a simple allowlisted command.

    The program must be spelled as a bare name: ``./ls`` or ``/bin/ls``
    could be any binary wearing a safe name, so a path asks. A safe
    segment inside a longer line contributes no kind to the union
    (``ls && rm x`` is delete only); ``safe`` itself is whole-line only.
    """
    if not words or words[0] not in SAFE_COMMANDS:
        return False
    if any(not _METACHARACTERS.isdisjoint(word) for word in words):
        return False
    name, arguments = words[0], words[1:]
    if any(any(char in argument for char in "*?[") for argument in arguments):
        # A glob expands to file names the classification cannot see,
        # and a name like ``-o`` then reads as an option: ``sort *``
        # in a folder holding ``-o`` and a victim writes the victim
        # (review-424).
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


def _segment_kinds(segment: list[str]) -> set[ShellKind]:
    """The kinds one segment carries; empty for a safe or empty segment."""
    name, arguments = _command_word(segment)
    if name == "sudo":
        return {"refused"}
    kinds: set[ShellKind] = set()
    if name == "osascript":
        kinds.add("always_ask")
    if is_delete(name, arguments):
        kinds.add("delete")
    if is_send(name, arguments):
        kinds.add("send")
    if name == "git":
        kinds |= git_kinds(arguments, lambda line: classify_shell(line).kinds)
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
    still blocks the line. ``refused`` stands alone: the gate refuses
    the whole line before anything runs.
    """
    if not command.strip():
        return ShellVerdict(frozenset({"refused"}), "The command is empty.")
    segments = _segments(command)
    if segments is None:
        if re.search(r"\bsudo\b", command):
            return _verdict(frozenset({"refused"}))
        if re.search(r"\bosascript\b", command):
            return _verdict(frozenset({"always_ask"}))
        return ShellVerdict(
            frozenset({"run_commands"}), "A command the classification cannot read."
        )
    if _is_safe(command, segments):
        return _verdict(frozenset({"safe"}))
    kinds: set[ShellKind] = set()
    for segment in segments:
        kinds |= _segment_kinds(segment)
    if "refused" in kinds:
        return _verdict(frozenset({"refused"}))
    return _verdict(frozenset(kinds or {"run_commands"}))
