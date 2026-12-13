"""What a shell command line is, for the approval gate (task 321).

The boundary is taint plus the sandbox; this labels the approval card,
decides which permission categories apply and which lines run without a
card (docs/architecture/hands.md). Dot's 5,230-line parser is not ported.

A line runs without a card (``safe``) only when it is one simple command:

- no character zsh treats specially outside quotes (``$ \\ ; | & < >``,
  backtick, parentheses, braces, glob characters, ``~ # ! ^``, a newline),
  no ``$``, backtick, backslash or ``!`` inside double quotes, no control
  character, and no word that starts with ``=``;
- its first word written bare (no quotes, no path) and on ``SAFE_COMMANDS``;
- every word that starts with ``-`` equal to one of that command's allowed
  flags, exactly: no prefix or abbreviation matching, and ``--x=y`` is split
  so ``--x`` must be allowed. A flag the list does not name asks.

The shell tool adds one more rule: every operand resolves inside the Max
workspace (:func:`operands_inside`). Anything else is ``run_commands``;
delete patterns add ``delete`` and network senders add ``send``.

``sudo`` is refused in every form, and ``osascript`` always asks. Both are
recognised after removing quotes and backslashes and taking the last path
component (``s''udo``, ``\\sudo``, ``/usr/bin/sudo``), and a glob word that
could expand to either name counts as it. This is best effort: a variable
or an interpreter can still reach ``osascript``; the spawn helper's
disclaim is what keeps MaxAgent's grants away from it.
"""

import fnmatch
import os
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

type ShellKind = Literal["safe", "command", "osascript", "refused"]
type ShellRisk = Literal["delete", "send"]

#: Characters zsh acts on outside quotes; any of them makes a line not simple.
_UNQUOTED_SPECIAL = frozenset("$\\;|&<>`(){}[]*?~#!^\n\r")
#: Characters zsh still acts on inside double quotes.
_DOUBLE_QUOTED_SPECIAL = frozenset("$`\\!\n\r")
#: A shell word boundary, for the name scan of any line, compound or not.
_WORD_SPLIT = re.compile(r"[\s;|&<>()`{}]+")
_QUOTING = re.compile(r"""['"\\]""")
_GLOB = frozenset("*?[")

#: The commands that may run without a card, each with the only flags it
#: may carry, matched exactly. A command whose flags could not be made
#: safe (``sort``, ``base64``, ``rg``, ``find``, ``fd``, ``tree``) is not
#: here at all; ``awk``, ``less``, ``more`` and ``printenv`` neither.
SAFE_COMMANDS: dict[str, frozenset[str]] = {
    "ls": frozenset(
        {"-l", "-a", "-A", "-h", "-R", "-1", "-t", "-S", "-r", "-d", "-F"}
        | {"-la", "-al", "-lh", "-lah", "-alh", "-lt", "-ltr", "-lS", "-lA"}
    ),
    "cat": frozenset({"-n", "-b"}),
    "head": frozenset({"-n", "-c"}),
    "tail": frozenset({"-n", "-c", "-r"}),
    "wc": frozenset({"-l", "-w", "-c", "-m"}),
    "cut": frozenset({"-d", "-f", "-c"}),
    "grep": frozenset(
        {"-r", "-R", "-n", "-i", "-l", "-L", "-c", "-v", "-w", "-x", "-E", "-F", "-o", "-h"}
        | {"-H", "-e", "-rn", "-ri", "-rl", "-rni", "-rin", "-in", "-ni", "-il", "-li"}
    ),
    "pwd": frozenset(),
    "echo": frozenset({"-n"}),
    "date": frozenset({"-u"}),
    "whoami": frozenset(),
    "id": frozenset({"-u", "-g", "-un", "-gn"}),
    "uname": frozenset({"-a", "-m", "-r", "-s", "-n", "-v", "-p"}),
    "sw_vers": frozenset({"--productName", "--productVersion", "--buildVersion"}),
    "which": frozenset({"-a"}),
    "df": frozenset({"-h", "-k"}),
    "du": frozenset({"-h", "-s", "-sh", "-hs", "-k"}),
    "stat": frozenset({"-x"}),
    "file": frozenset({"-b", "-I"}),
    "diff": frozenset({"-u", "-q", "-r"}),
    "cmp": frozenset({"-s", "-l"}),
    "basename": frozenset(),
    "dirname": frozenset(),
    "realpath": frozenset(),
    "readlink": frozenset({"-f"}),
    "true": frozenset(),
    "false": frozenset(),
    "sleep": frozenset(),
    "seq": frozenset({"-w"}),
    "jq": frozenset({"-r", "-c", "-S", "-e"}),
    "md5": frozenset({"-q", "-r"}),
    "shasum": frozenset({"-a"}),
    "uptime": frozenset(),
    "hexdump": frozenset({"-C", "-n"}),
    "strings": frozenset({"-a", "-n"}),
    "od": frozenset({"-c", "-x"}),
}

#: Auto-run commands whose output carries no outside content, so their
#: result does not taint the conversation. Every other shell result does.
UNTAINTING_COMMANDS = frozenset({"pwd", "date", "whoami", "uname", "ls"})

#: Commands that delete: their presence anywhere labels the line ``delete``.
_DELETERS = frozenset({"rm", "rmdir", "unlink", "srm", "shred", "trash"})
#: Commands that reach the network: the line is ``send``.
_SENDERS = frozenset(
    {
        "curl",
        "wget",
        "ssh",
        "scp",
        "sftp",
        "rsync",
        "ftp",
        "nc",
        "ncat",
        "netcat",
        "socat",
        "telnet",
        "mail",
        "sendmail",
        "gh",
        "http",
        "https",
        "aria2c",
        "nscurl",
    }
)
#: ``git`` subcommands that send.
_GIT_SENDS = frozenset({"push", "send-email", "request-pull"})


@dataclass(frozen=True, slots=True)
class ShellClass:
    """The gate's reading of one command line.

    ``words`` holds a ``safe`` line's words (quotes removed), for the
    workspace check; it is empty for every other kind.
    """

    kind: ShellKind
    risks: tuple[ShellRisk, ...]
    words: tuple[str, ...]


def _name(word: str) -> str:
    """A word as a command name: quotes and backslashes removed, last path part."""
    return _QUOTING.sub("", word).rsplit("/", 1)[-1]


def _names(command: str) -> frozenset[str]:
    """Every word of a line as a command name, compound or not."""
    return frozenset(_name(word) for word in _WORD_SPLIT.split(command) if word)


def _could_be(names: frozenset[str], target: str) -> bool:
    """Whether a name is ``target`` or a glob that could expand to it."""
    return any(
        name == target or (not _GLOB.isdisjoint(name) and fnmatch.fnmatchcase(target, name))
        for name in names
    )


def _is_simple(command: str) -> bool:
    """Whether zsh reads ``command`` as one plain command, by a quote-aware scan."""
    quote = ""
    word_start = True
    for char in command:
        if ord(char) < 0x20 or ord(char) == 0x7F:
            return False
        if quote == "'":
            quote = "" if char == "'" else quote
        elif quote == '"':
            if char in _DOUBLE_QUOTED_SPECIAL:
                return False
            quote = "" if char == '"' else quote
        elif char in "'\"":
            quote = char
        elif char in _UNQUOTED_SPECIAL or (word_start and char == "="):
            return False
        word_start = quote == "" and char.isspace()
    return quote == ""


def _flags_allowed(words: tuple[str, ...], allowed: frozenset[str]) -> bool:
    """Whether every flag word is exactly an allowed flag (``--x=y`` split)."""
    return all(
        word.split("=", 1)[0] in allowed if word.startswith("--") else word in allowed
        for word in words
        if word.startswith("-")
    )


def _safe_words(command: str) -> tuple[str, ...] | None:
    """The words of a line that may run without a card, or ``None``."""
    if not _is_simple(command):
        return None
    try:
        words = tuple(shlex.split(command, posix=True))
    except ValueError:
        return None
    if not words or command.split(maxsplit=1)[0] != words[0]:
        return None
    allowed = SAFE_COMMANDS.get(words[0])
    if allowed is None or not _flags_allowed(words[1:], allowed):
        return None
    return words


def _risks(command: str, names: frozenset[str]) -> tuple[ShellRisk, ...]:
    words = frozenset(_WORD_SPLIT.split(command))
    found: list[ShellRisk] = []
    deletes_by_git = "git" in names and "clean" in names
    if names & _DELETERS or "-delete" in words or deletes_by_git:
        found.append("delete")
    if names & _SENDERS or ("git" in names and not _GIT_SENDS.isdisjoint(names)):
        found.append("send")
    return tuple(found)


def classify_command(command: str) -> ShellClass:
    """The gate's reading of ``command`` (see the module docstring)."""
    names = _names(command)
    if "sudo" in names:
        return ShellClass("refused", (), ())
    risks = _risks(command, names)
    if _could_be(names, "osascript") or _could_be(names, "sudo") or "$'" in command:
        return ShellClass("osascript", risks, ())
    words = _safe_words(command)
    if words is not None and not risks:
        return ShellClass("safe", (), words)
    return ShellClass("command", risks, ())


def operands(words: tuple[str, ...]) -> tuple[str, ...]:
    """A safe line's operands: every non-flag word after the command, and
    the value of each ``--x=y`` flag."""
    found: list[str] = []
    for word in words[1:]:
        if not word.startswith("-"):
            found.append(word)
        elif word.startswith("--") and "=" in word:
            found.append(word.split("=", 1)[1])
    return tuple(found)


def operands_inside(
    words: tuple[str, ...], cwd: Path, workspace: Path, resolve: Callable[[str], str]
) -> bool:
    """Whether ``cwd`` and every operand resolve inside ``workspace``.

    Every operand counts as a path, a pattern or a number included: one
    that resolves outside makes the line ask. ``resolve`` is the realpath
    adapter, so a link inside the workspace to a file outside counts as
    outside.
    """
    root = Path(resolve(str(workspace)))
    paths = (str(cwd), *(os.path.join(cwd, operand) for operand in operands(words)))
    return all(Path(resolve(path)).is_relative_to(root) for path in paths)


def untainting(found: ShellClass) -> bool:
    """Whether an auto-run line's output carries no outside content."""
    return found.kind == "safe" and found.words[0] in UNTAINTING_COMMANDS


#: What the model reads when a line holds ``sudo``.
SUDO_REFUSAL = (
    "sudo is refused: Max never runs a command as root. Tell the owner the exact "
    "command so they can run it themselves."
)
