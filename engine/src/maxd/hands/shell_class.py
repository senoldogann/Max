"""What a shell command line is, for the approval gate (task 321).

The boundary is taint plus the sandbox; this only labels the approval card
and decides which permission categories apply (docs/architecture/hands.md).
Dot's 5,230-line parser is not ported. A line runs without asking only when
it is one simple command: no ``$ \\ ; | & < >``, backtick, parenthesis or
newline, its first word on a trimmed allowlist (from Dot's
``policy/shell.py``) and none of that command's denied flags present.
Anything else is ``run_commands``; delete patterns add ``delete`` and
network senders add ``send``. ``osascript`` always asks, and ``sudo`` is
refused outright: the owner runs it.
"""

import re
import shlex
from dataclasses import dataclass
from typing import Literal

type ShellKind = Literal["safe", "command", "osascript", "refused"]
type ShellRisk = Literal["delete", "send"]

#: A character that makes a line more than one simple command.
_COMPOUND = re.compile(r"[$\\;|&<>`()\n\r]")
#: A shell word boundary: what separates command words in a compound line.
_WORD_SPLIT = re.compile(r"[\s;|&<>()`'\"{}]+")

#: The allowlist, each command with the flags that make it write, run
#: another program or never end. A short flag here also matches inside a
#: cluster (``tail -fn5``). ``awk``, ``less``, ``more`` and ``printenv``
#: are left out on purpose (hands.md).
SAFE_COMMANDS: dict[str, frozenset[str]] = {
    "ls": frozenset(),
    "cat": frozenset(),
    "head": frozenset(),
    "tail": frozenset({"-f", "-F", "--follow", "--retry"}),
    "wc": frozenset(),
    "sort": frozenset({"-o", "--output", "--compress-program"}),
    "cut": frozenset(),
    "tr": frozenset(),
    "grep": frozenset(),
    "egrep": frozenset(),
    "fgrep": frozenset(),
    "rg": frozenset({"--pre", "--pre-glob", "--search-zip", "-z"}),
    "fd": frozenset({"-x", "--exec", "-X", "--exec-batch"}),
    "find": frozenset(
        {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"}
    ),
    "pwd": frozenset(),
    "echo": frozenset(),
    "printf": frozenset({"-v"}),
    "date": frozenset({"-s", "--set", "-f"}),
    "which": frozenset(),
    "whoami": frozenset(),
    "id": frozenset(),
    "uname": frozenset(),
    "sw_vers": frozenset(),
    "df": frozenset(),
    "du": frozenset(),
    "pgrep": frozenset(),
    "stat": frozenset(),
    "file": frozenset({"-C", "--compile"}),
    "diff": frozenset({"--to-file", "--from-file"}),
    "cmp": frozenset(),
    "basename": frozenset(),
    "dirname": frozenset(),
    "realpath": frozenset(),
    "readlink": frozenset(),
    "true": frozenset(),
    "false": frozenset(),
    "sleep": frozenset(),
    "seq": frozenset(),
    "jq": frozenset(),
    "column": frozenset(),
    "nl": frozenset(),
    "rev": frozenset(),
    "md5": frozenset(),
    "shasum": frozenset(),
    "uptime": frozenset(),
    "vm_stat": frozenset(),
    "mdfind": frozenset(),
    "mdls": frozenset(),
    "hexdump": frozenset(),
    "strings": frozenset(),
    "od": frozenset(),
    "base64": frozenset({"-o", "--output"}),
    "tree": frozenset({"-o"}),
    "lsof": frozenset(),
}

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
    """The gate's reading of one command line."""

    kind: ShellKind
    risks: tuple[ShellRisk, ...]


def _base(word: str) -> str:
    """A word as a command name: ``/bin/rm`` and ``rm`` are both ``rm``."""
    return word.rsplit("/", 1)[-1]


def _words(command: str) -> tuple[str, ...]:
    """Every word of a line, compound or not, for the label scan."""
    return tuple(word for word in _WORD_SPLIT.split(command) if word)


def _has_denied_flag(words: tuple[str, ...], denied: frozenset[str]) -> bool:
    """Whether any of ``words`` is, starts with ``flag=`` or clusters a denied flag."""
    shorts = {flag[1] for flag in denied if len(flag) == 2 and flag[0] == "-"}
    for word in words:
        if word in denied or any(word.startswith(f"{flag}=") for flag in denied):
            return True
        if word.startswith("-") and not word.startswith("--") and shorts & set(word[1:]):
            return True
    return False


def _simple_words(command: str) -> tuple[str, ...] | None:
    """The words of a single simple command, or ``None`` when it is more than that."""
    if _COMPOUND.search(command):
        return None
    try:
        words = tuple(shlex.split(command, posix=True))
    except ValueError:
        return None
    return words or None


def _is_safe(command: str) -> bool:
    words = _simple_words(command)
    if words is None:
        return False
    denied = SAFE_COMMANDS.get(words[0])
    return denied is not None and not _has_denied_flag(words[1:], denied)


def _risks(words: tuple[str, ...]) -> tuple[ShellRisk, ...]:
    names = {_base(word) for word in words}
    found: list[ShellRisk] = []
    deletes_by_git = "git" in names and "clean" in words
    if names & _DELETERS or "-delete" in words or deletes_by_git:
        found.append("delete")
    if names & _SENDERS or ("git" in names and not _GIT_SENDS.isdisjoint(words)):
        found.append("send")
    return tuple(found)


def classify_command(command: str) -> ShellClass:
    """The gate's reading of ``command`` (see the module docstring)."""
    words = _words(command)
    names = {_base(word) for word in words}
    if "sudo" in names:
        return ShellClass("refused", ())
    risks = _risks(words)
    if "osascript" in names:
        return ShellClass("osascript", risks)
    if not risks and _is_safe(command):
        return ShellClass("safe", ())
    return ShellClass("command", risks)


#: What the model reads when a line holds ``sudo``.
SUDO_REFUSAL = (
    "sudo is refused: Max never runs a command as root. Tell the owner the exact "
    "command so they can run it themselves."
)
