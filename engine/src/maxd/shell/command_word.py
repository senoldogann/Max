"""The program one shell segment runs, unwrapping prefixes (task 321).

Split from :mod:`maxd.shell.classify` (the 400-line limit): leading
assignments, prefix commands (``env``, ``nice``, ``xargs``) and zsh
precommand modifiers (``noglob``, ``command``, ``exec``) are unwrapped
so a segment classifies as what it actually runs, flag clusters,
``--`` and prefix flag values included (review-424-r2, r3).
"""

import re
from pathlib import PurePosixPath

#: Prefix words that run the command after them; the scan unwraps them so
#: ``env sudo ...`` and ``nohup rm ...`` classify as what they run.
_PREFIX_COMMANDS = frozenset({"env", "nice", "nohup", "time", "stdbuf", "xargs"})
#: Prefix flags whose value is the next word, so ``nice -n 5 rm`` and
#: ``xargs -I {} rm`` unwrap to ``rm``, not to the value (review-424-r3).
_PREFIX_VALUE_FLAGS: dict[str, frozenset[str]] = {
    "nice": frozenset({"-n", "--adjustment"}),
    "xargs": frozenset(
        {
            "-I",
            "-i",
            "-n",
            "-P",
            "-L",
            "-l",
            "-s",
            "-E",
            "-e",
            "-d",
            "-a",
            "--max-args",
            "--max-procs",
            "--max-lines",
            "--max-chars",
            "--replace",
            "--eof",
            "--delimiter",
            "--arg-file",
        }
    ),
    "stdbuf": frozenset({"-i", "-o", "-e", "--input", "--output", "--error"}),
    "env": frozenset({"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}),
}
#: zsh precommand modifiers: they change how the next command is read or
#: run, never what it is, so ``noglob rm ...`` and ``- rm ...`` classify
#: as the command after them (review-424-r2). Unlike the prefixes above
#: they take no flags of their own to skip (``command -v`` names a lookup,
#: not a run, and stays unreadable as a command word below).
_PRECOMMAND_MODIFIERS = frozenset({"noglob", "nocorrect", "builtin", "command", "exec", "-"})
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def command_word(segment: list[str]) -> tuple[str, list[str]]:
    """The program a segment runs (basename) and its arguments.

    Leading assignments and prefix commands are unwrapped; a prefix's own
    flags and assignments are skipped with it. An empty segment or one
    of only assignments runs nothing and answers ``""``.
    """
    words = list(segment)
    while words:
        word = words[0]
        if _ASSIGNMENT.match(word):
            words.pop(0)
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
                # all run rm (review-424-r3).
                while words and words[0].startswith("-") and words[0] != "-":
                    flag = words.pop(0)
                    if flag == "--":
                        break
                    if "a" in flag[1:]:
                        # ``-a`` takes the rest of its cluster, or the
                        # next word, as the program's argv[0].
                        if flag.endswith("a") and words:
                            words.pop(0)
                        break
            continue
        if name in _PREFIX_COMMANDS:
            words.pop(0)
            value_flags = _PREFIX_VALUE_FLAGS.get(name, frozenset())
            while words and (words[0].startswith("-") or _ASSIGNMENT.match(words[0])):
                flag = words.pop(0)
                if flag == "--":
                    break
                if flag in value_flags and words:
                    words.pop(0)
            continue
        return name, words[1:]
    return "", []
