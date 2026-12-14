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
- ``delete`` / ``send``: delete patterns and network senders, mapped to
  the existing categories of those names.
- ``always_ask``: ``osascript``, which can drive other apps; it asks in
  every mode.
- ``refused``: ``sudo`` (the owner runs it) and an empty command. Refused
  before the gate, so no approval can allow it.
"""

import re
import shlex
from dataclasses import dataclass
from typing import Literal

from maxd.shell.command_word import command_word as _command_word

type ShellKind = Literal["safe", "run_commands", "delete", "send", "always_ask", "refused"]


@dataclass(frozen=True, slots=True)
class ShellVerdict:
    kind: ShellKind
    reason: str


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
#: (``xxd in out``) or sets state (``hostname name``): the most
#: positional arguments a safe call may carry.
_MAX_POSITIONAL: dict[str, int] = {"xxd": 1, "hostname": 0}

#: Characters that make a line more than one simple command, or expand
#: something the classification cannot read. A line holding any of them
#: is never ``safe``.
_METACHARACTERS = frozenset("$\\;|&<>\n\r`(){}")

_DELETE_COMMANDS = frozenset({"rm", "rmdir", "unlink", "shred", "srm", "trash"})
_SEND_COMMANDS = frozenset(
    {
        "ssh",
        "nc",
        "ncat",
        "netcat",
        "socat",
        "scp",
        "sftp",
        "ftp",
        "tftp",
        "telnet",
        "mail",
        "sendmail",
        "msmtp",
    }
)
_SEPARATORS = frozenset({";", "|", "&", "&&", "||", "(", ")", "\n"})


def _segments(command: str) -> list[list[str]] | None:
    """The command's segments of words, split on shell separators.

    ``None`` when the line does not tokenize (an unbalanced quote): the
    caller falls back to a raw scan for the refused and always-ask
    names, and nothing unreadable is ever safe.
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";|&<>()")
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


#: ``find`` primaries that run a command per match; with ``rm`` after
#: them the find deletes (review-424-r2).
_FIND_RUN_PRIMARIES = frozenset({"-exec", "-execdir", "-ok", "-okdir"})


#: git global options whose value is the next word; the subcommand
#: follows them (``git -C repo rm``, review-424-r3).
_GIT_VALUE_OPTIONS = frozenset(
    {
        "-C",
        "-c",
        "--git-dir",
        "--work-tree",
        "--namespace",
        "--super-prefix",
        "--config-env",
        "--exec-path",
    }
)


def _git_subcommand(arguments: list[str]) -> str:
    """The git subcommand after its global options, or ``""``."""
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "--":
            index += 1
            break
        if not argument.startswith("-") or argument == "-":
            break
        index += 2 if argument in _GIT_VALUE_OPTIONS else 1
    return arguments[index] if index < len(arguments) else ""


def _is_delete(name: str, arguments: list[str]) -> bool:
    if name in _DELETE_COMMANDS:
        return True
    if name == "find":
        if "-delete" in arguments:
            return True
        for index, argument in enumerate(arguments):
            if argument in _FIND_RUN_PRIMARIES and index + 1 < len(arguments):
                # ``-exec unlink``, ``-execdir rmdir`` and ``-exec env rm``
                # delete just as ``-exec rm`` does (review-424-r3).
                inner, _ = _command_word(arguments[index + 1 :])
                if inner in _DELETE_COMMANDS:
                    return True
        return False
    return name == "git" and _git_subcommand(arguments) in ("clean", "rm")


def _is_send(name: str, arguments: list[str]) -> bool:
    if name in _SEND_COMMANDS:
        return True
    if name == "git":
        return _git_subcommand(arguments) == "push"
    if name == "curl":
        return any(
            argument.startswith(("--data", "--form", "--upload", "--json", "--request"))
            # A short-flag cluster carrying d, F, T or X sends:
            # ``curl -sd @file URL`` (review-424-r3).
            or (
                argument.startswith("-")
                and not argument.startswith("--")
                and any(letter in argument[1:] for letter in "dFTX")
            )
            for argument in arguments
        )
    if name == "wget":
        return any(argument.startswith(("--post-data", "--post-file")) for argument in arguments)
    return name == "rsync" and any(":" in argument for argument in arguments)


def _flag_denied(name: str, arguments: list[str]) -> bool:
    long_flags = _DENIED_LONG_FLAGS.get(name, ())
    short_flags = _DENIED_SHORT_FLAGS.get(name, frozenset())
    positional = 0
    flags_done = False
    for argument in arguments:
        if flags_done or not argument.startswith("-") or argument == "-":
            positional += 1
            continue
        if argument == "--":
            flags_done = True
            continue
        if argument.startswith("--"):
            if any(argument == flag or argument.startswith(flag + "=") for flag in long_flags):
                return True
            continue
        if not short_flags.isdisjoint(argument[1:]):
            return True
    limit = _MAX_POSITIONAL.get(name)
    return limit is not None and positional > limit


def _is_safe(command: str, segments: list[list[str]]) -> bool:
    """Whether the line is one simple allowlisted command.

    The program must be spelled as a bare name: ``./ls`` or ``/bin/ls``
    could be any binary wearing a safe name, so a path asks.
    """
    if len(segments) != 1 or not _METACHARACTERS.isdisjoint(command):
        return False
    words = segments[0]
    if not words or words[0] not in SAFE_COMMANDS:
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


def classify_shell(command: str) -> ShellVerdict:
    """The gate kind of one command line, with the reason the card reads."""
    if not command.strip():
        return ShellVerdict("refused", "The command is empty.")
    segments = _segments(command)
    if segments is None:
        if re.search(r"\bsudo\b", command):
            return ShellVerdict("refused", "sudo is refused; the owner runs it.")
        if re.search(r"\bosascript\b", command):
            return ShellVerdict("always_ask", "osascript always asks.")
        return ShellVerdict("run_commands", "A command the classification cannot read.")
    found: list[tuple[str, list[str]]] = [_command_word(segment) for segment in segments]
    names = [name for name, _ in found]
    if "sudo" in names:
        return ShellVerdict("refused", "sudo is refused; the owner runs it.")
    if "osascript" in names:
        return ShellVerdict("always_ask", "osascript always asks.")
    if any(_is_delete(name, arguments) for name, arguments in found):
        return ShellVerdict("delete", "This deletes files.")
    if any(_is_send(name, arguments) for name, arguments in found):
        return ShellVerdict("send", "This sends data over the network.")
    if _is_safe(command, segments):
        return ShellVerdict("safe", "A simple read-only command.")
    return ShellVerdict("run_commands", "A command outside the read-only allowlist.")
