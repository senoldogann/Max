"""The shell's read-only allowlist (tasks 321 and 719).

Split from :mod:`maxd.shell.classify`. ``ps``, ``top``, ``sysctl``,
``memory_pressure``, ``pmset`` and ``diskutil`` each read the machine's
state in some forms and change it, hang or print secrets in others.
:func:`system_check_reads` admits only the reading forms;
:mod:`maxd.shell.flags` refuses their writing flags.
"""

#: Read-only commands that may run without asking, trimmed from Dot's
#: list: no ``awk``/``less``/``more``/``printenv``, no ``open``/``say``,
#: no state-mutating builtins. The system checks (``ps``, ``top``,
#: ``sysctl``, ``memory_pressure``, ``pmset``, ``diskutil``) are safe
#: only in their read forms, see ``system_check_reads`` (task 719).
READERS: frozenset[str] = frozenset(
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

#: System checks on the shell allowlist, safe in their read forms only.
SYSTEM_CHECKS: frozenset[str] = frozenset(
    {"ps", "top", "sysctl", "memory_pressure", "pmset", "diskutil", "iostat", "netstat"}
)

#: ``diskutil`` verbs that only read.
_DISKUTIL_READS = frozenset({"list", "info"})


def _top_samples_bounded(arguments: list[str]) -> bool:
    """Whether ``top`` runs a bounded number of samples (``-l N``, N from
    1 to 10); without one, or with ``-l 0``, it never ends."""
    for index, argument in enumerate(arguments):
        if argument == "-l" and index + 1 < len(arguments):
            value = arguments[index + 1]
        elif argument.startswith("-l") and len(argument) > 2:
            value = argument[2:]
        else:
            continue
        return value.isdigit() and 1 <= int(value) <= 10
    return False


def _ps_reads(arguments: list[str]) -> bool:
    """Whether ``ps`` lists processes without their environment. BSD
    words without a dash (``ps aux``) are option letters too, and ``e``
    or ``E`` in either form prints every process's environment."""
    if arguments and not arguments[0].startswith("-"):
        return arguments[0].isalpha() and not {"e", "E"} & set(arguments[0])
    return True


def system_check_reads(name: str, arguments: list[str]) -> bool:
    """Whether a system check reads only (task 719): ``sysctl`` with no
    ``name=value``, ``memory_pressure`` with no simulated pressure,
    ``top`` with a bounded sample count, ``pmset -g``, ``diskutil list``
    and ``diskutil info``. Other commands pass through unchanged."""
    match name:
        case "ps":
            return _ps_reads(arguments)
        case "top":
            return _top_samples_bounded(arguments)
        case "sysctl":
            return not any("=" in argument for argument in arguments)
        case "memory_pressure":
            return all(argument == "-Q" for argument in arguments)
        case "pmset":
            return bool(arguments) and arguments[0] == "-g"
        case "diskutil":
            return bool(arguments) and arguments[0] in _DISKUTIL_READS
        case _:
            return True
