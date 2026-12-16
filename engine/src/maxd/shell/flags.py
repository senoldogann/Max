"""Which flags and positionals take an allowlisted reader out of ``safe``.

Split from :mod:`maxd.shell.classify` (task 589). A long flag matches a
denied one the way GNU ``getopt_long`` resolves it: any prefix of a
denied flag (``sort --out=v``, ``file --comp m``) refuses, unambiguous
or not, since an ambiguous one fails before it does anything. Short
letters refuse inside a cluster (``sort -ro``). ``xxd`` parses each
word by its first letter, without clusters (``-ps`` is ``-p``), so it
is read that way here: ``xxd -ps in out`` writes ``out`` (task 589).
"""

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
    # macOS 26 accepts the long output option, its prefixes, and =FILE.
    "mdls": ("--plist",),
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
    # mdls's options take a single dash; ``-plist file`` writes the
    # attributes to ``file``, so any ``-p…`` word (``-plist``, ``-p``,
    # ``-pl``) is a writer (task 589, review-531-r1).
    "mdls": frozenset("p"),
    # ``-e`` and ``-E`` print every process's environment (task 719).
    "ps": frozenset("eE"),
    # ``-w`` sets a value; ``-f`` loads values from a file.
    "sysctl": frozenset("wf"),
}

#: Most positional arguments a safe call may carry, where an extra one
#: writes a file (``xxd in out``, ``base64 in out``) or sets state
#: (``hostname name``); value flags below keep their value out of the
#: count (r4). ``base64`` has none: its ``-i`` value counts, so
#: ``base64 -i in out`` asks whichever base64 reads it (task 589).
_MAX_POSITIONAL: dict[str, int] = {"xxd": 1, "hostname": 0, "uniq": 1, "base64": 1}
_POSITIONAL_VALUE_FLAGS: dict[str, frozenset[str]] = {
    "uniq": frozenset({"-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"}),
    "xxd": frozenset({"-c", "-g", "-l", "-o", "-s", "-n"}),
    # Value flags whose words (``-o pcpu,pmem,comm``) hold letters that
    # are not options.
    "ps": frozenset({"-o", "-O", "-p", "-U", "-u", "-G", "-g", "-t", "-M", "-N"}),
}

#: Commands whose option parser stops at the first positional, so every
#: later word is a file argument and the second one is the output file
#: (``uniq in -x.zsh`` writes ``-x.zsh``, ``xxd in -c`` writes ``-c``).
#: macOS ``base64`` rejects the extra positional instead, so it is not
#: listed (review-531-r1).
_OUTPUT_POSITIONAL: frozenset[str] = frozenset({"uniq", "xxd"})

#: Programs reading each dash word by its first letter, with no
#: clusters; a value flag takes the next word only when it stands
#: alone (``-s 4``), and is attached otherwise (``-s4``).
_FIRST_LETTER_PARSERS = frozenset({"xxd"})


def _long_denied(argument: str, long_flags: tuple[str, ...]) -> bool:
    """Whether a ``--flag[=value]`` word names a denied long flag: any
    prefix of one (getopt_long abbreviations, review-424-r4, task 589),
    or one with a suffix (over-refuses, never leaks)."""
    flag_name = argument.partition("=")[0]
    return any(flag.startswith(flag_name) or flag_name.startswith(flag) for flag in long_flags)


def _first_letter_step(
    argument: str, short_flags: frozenset[str], value_flags: frozenset[str]
) -> tuple[bool, int]:
    """(denied, words consumed after it) for a first-letter parser."""
    if argument[1] in short_flags:
        return True, 0
    return False, 1 if argument in value_flags else 0


def _cluster_step(
    argument: str, short_flags: frozenset[str], value_flags: frozenset[str]
) -> tuple[bool, int]:
    """(denied, words consumed after it) for a getopt short cluster."""
    letters = argument[1:]
    for position, letter in enumerate(letters):
        if letter in short_flags:
            return True, 0
        if f"-{letter}" in value_flags:
            # The rest of the cluster, or else the next word, is the value.
            return False, 1 if position == len(letters) - 1 else 0
    return False, 0


def flag_denied(name: str, arguments: list[str]) -> bool:
    """Whether ``name arguments`` writes, runs a program or follows: a
    denied flag, or more positionals than ``name`` may take."""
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
            # A non-permuting parser stops at the first positional:
            # every later word, dash words included, is a file argument.
            if name in _OUTPUT_POSITIONAL:
                flags_done = True
            continue
        if argument == "--":
            flags_done = True
            continue
        if argument.startswith("--"):
            if _long_denied(argument, long_flags):
                return True
            if argument.partition("=")[0] in value_flags and "=" not in argument:
                index += 1  # the flag's value is not a positional
            continue
        step = _first_letter_step if name in _FIRST_LETTER_PARSERS else _cluster_step
        denied, consumed = step(argument, short_flags, value_flags)
        if denied:
            return True
        index += consumed
    limit = _MAX_POSITIONAL.get(name)
    return limit is not None and positional > limit
