"""The program one shell segment runs, unwrapping prefixes (task 321).

Split from :mod:`maxd.shell.classify` (the 400-line limit): leading
assignments, reserved words, prefix commands (``env``, ``nice``,
``xargs``, ``caffeinate``, ``arch``, ``script``) and zsh precommand
modifiers (``noglob``, ``command``, ``exec``) are unwrapped so a segment
classifies as what it actually runs, flag clusters, ``--`` and prefix
flag values included (review-424-r2, r3, r4). An embedded command line
(``env -S 'rm x'``, ``sh -c 'rm x'``) is spliced in and unwrapped the
same way.
"""

import re
import shlex
from pathlib import PurePosixPath

#: Prefix words that run the command after them; the scan unwraps them so
#: ``env sudo ...`` and ``nohup rm ...`` classify as what they run.
_PREFIX_COMMANDS = frozenset(
    {"env", "nice", "nohup", "time", "stdbuf", "xargs", "caffeinate", "arch"}
)
#: Prefix flags whose value is the next word, so ``nice -n 5 rm`` and
#: ``xargs -I {} rm`` unwrap to ``rm``, not to the value (review-424-r3).
#: BSD xargs ``-J``/``-R``/``-S`` and env ``-P`` joined in review-424-r4.
_PREFIX_VALUE_FLAGS: dict[str, frozenset[str]] = {
    "nice": frozenset({"-n", "--adjustment"}),
    "xargs": frozenset(
        {
            "-I",
            "-n",
            "-P",
            "-L",
            "-s",
            "-E",
            "-d",
            "-a",
            "-J",
            "-R",
            "-S",
            "--max-args",
            "--max-procs",
            "--max-lines",
            "--max-chars",
            "--replace",
            "--eof",
            "--delimiter",
            "--arg-file",
            "--process-slot-var",
        }
    ),
    "stdbuf": frozenset({"-i", "-o", "-e", "--input", "--output", "--error"}),
    "env": frozenset({"-u", "--unset", "-C", "--chdir", "-P", "--argv0"}),
    "caffeinate": frozenset({"-t", "-w"}),
    "arch": frozenset({"-arch", "-e"}),
}
#: zsh precommand modifiers: they change how the next command is read or
#: run, never what it is, so ``noglob rm ...`` and ``- rm ...`` classify
#: as the command after them (review-424-r2). Unlike the prefixes above
#: they take no flags of their own to skip (``command -v`` names a lookup,
#: not a run, and stays unreadable as a command word below).
_PRECOMMAND_MODIFIERS = frozenset({"noglob", "nocorrect", "builtin", "command", "exec", "-"})
#: Reserved words that can head a segment without being the command:
#: ``{ sudo; }``, ``if true; then sudo; fi`` and ``! rm x`` run what
#: follows them (review-424-r4). ``for``/``case``/``select`` are absent:
#: the word after them is a variable or subject, not a command, and
#: their bodies arrive as ``do``/``then`` segments of their own.
_RESERVED_HEADS = frozenset(
    {"{", "}", "!", "if", "elif", "while", "until", "then", "else", "do", "coproc"}
)
#: Segment-closing reserved words; alone they run nothing.
_RESERVED_CLOSERS = frozenset({"fi", "done", "esac"})
#: Shells whose ``-c`` payload is a command line of its own.
_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def _splice(payload: str, rest: list[str]) -> list[str] | None:
    """An embedded command line's words ahead of ``rest``, or ``None``
    when the payload does not tokenize."""
    try:
        return shlex.split(payload) + rest
    except ValueError:
        return None


def _skip_prefix_flags(name: str, words: list[str]) -> list[str] | None:
    """``words`` past a prefix command's flags and assignments.

    ``None`` when an embedded command line (``env -S``) does not
    tokenize. A value flag at the end of a cluster takes the next word
    (``xargs -0J % rm``); with text after it in the cluster, that text
    is its value (``env -uFOO rm``).
    """
    value_flags = _PREFIX_VALUE_FLAGS.get(name, frozenset())
    while words and (words[0].startswith("-") or _ASSIGNMENT.match(words[0])):
        flag = words.pop(0)
        if flag == "--":
            break
        if _ASSIGNMENT.match(flag):
            continue
        if name == "env" and (flag == "--split-string" or flag.startswith("--split-string=")):
            payload = flag.partition("=")[2] or (words.pop(0) if words else "")
            return _splice(payload, words)
        if flag in value_flags:
            if words:
                words.pop(0)
            continue
        if flag.startswith("--"):
            continue
        letters = flag[1:]
        for index, letter in enumerate(letters):
            if name == "env" and letter == "S":
                # ``env -S 'rm x'`` runs the split string; the rest of
                # the cluster, or the next word, is that string (r4).
                payload = letters[index + 1 :] or (words.pop(0) if words else "")
                return _splice(payload, words)
            if f"-{letter}" in value_flags:
                if index == len(letters) - 1 and words:
                    words.pop(0)
                break
    return words


def _script_command(words: list[str]) -> list[str] | None:
    """``words`` past ``script``'s flags and typescript file.

    ``script -q /dev/null rm x`` runs ``rm``; ``script log`` alone runs
    an interactive shell and answers just ``script`` (review-424-r4).
    A ``-c`` payload (GNU script) is spliced like ``sh -c``.
    """
    while words and words[0].startswith("-") and words[0] != "-":
        flag = words.pop(0)
        if flag == "--":
            break
        if "c" in flag[1:] and not flag.startswith("--"):
            rest = flag[flag.index("c") + 1 :]
            payload = rest or (words.pop(0) if words else "")
            return _splice(payload, [])
        if flag.endswith("t") and words:
            words.pop(0)
    if words:
        words.pop(0)  # the typescript file; the command follows it
    return words


def _shell_command(words: list[str]) -> list[str] | None:
    """A shell's ``-c`` payload spliced in, or ``None`` without one."""
    index = 0
    while index < len(words):
        flag = words[index]
        if flag.startswith("-") and not flag.startswith("--") and "c" in flag[1:]:
            rest = flag[flag.index("c") + 1 :]
            if rest:
                return _splice(rest, [])
            if index + 1 < len(words):
                return _splice(words[index + 1], [])
            return None
        index += 1
    return None


def command_word(segment: list[str]) -> tuple[str, list[str]]:
    """The program a segment runs (basename) and its arguments.

    Leading assignments, reserved words and prefix commands are
    unwrapped; a prefix's own flags and assignments are skipped with
    it. An empty segment or one of only assignments runs nothing and
    answers ``""``.
    """
    words = list(segment)
    while words:
        word = words[0]
        if _ASSIGNMENT.match(word) or word in _RESERVED_HEADS:
            words.pop(0)
            continue
        if word in _RESERVED_CLOSERS:
            words.pop(0)
            if not words:
                return "", []
            continue
        if word == "function":
            words.pop(0)
            if words and words[0] not in ("{", "("):
                words.pop(0)  # the function name; the body follows
            continue
        if word == "repeat":
            words.pop(0)
            if words:
                words.pop(0)  # the count; ``do``/``{`` strips next round
            continue
        name = PurePosixPath(word).name
        if word in _PRECOMMAND_MODIFIERS or name in _PRECOMMAND_MODIFIERS:
            words.pop(0)
            if name == "command":
                # ``command -p`` still runs the command after it, with a
                # default PATH; ``-v``/``-V`` only look a name up, so a
                # cluster carrying them is not a run to unwrap. ``--``
                # ends the flags (review-424-r3: ``command -- rm``).
                while words and words[0].startswith("-") and words[0] != "-":
                    flag = words.pop(0)
                    if flag == "--":
                        break
                    if any(letter in flag[1:] for letter in "vV"):
                        return "command", words
            elif name == "exec":
                # ``exec -cl rm``, ``exec -- rm`` and ``exec -a name rm``
                # all run rm (review-424-r3); flags may follow the
                # ``-a`` value (``exec -a foo -c rm``, review-424-r4).
                while words and words[0].startswith("-") and words[0] != "-":
                    flag = words.pop(0)
                    if flag == "--":
                        break
                    if "a" in flag[1:] and flag.endswith("a") and words:
                        words.pop(0)  # argv[0]; more flags may follow
            continue
        if name == "script":
            spliced = _script_command(words[1:])
            if not spliced:
                return "script", words[1:]
            words = spliced
            continue
        if name in _SHELLS:
            spliced = _shell_command(words[1:])
            if spliced is None:
                return name, words[1:]
            words = spliced
            continue
        if name in _PREFIX_COMMANDS:
            spliced = _skip_prefix_flags(name, words[1:])
            if spliced is None:
                return name, words[1:]
            words = spliced
            continue
        return name, words[1:]
    return "", []
