"""Delete and send patterns one shell segment can match (task 321).

Split from :mod:`maxd.shell.classify` in review-424-r4, when a line
started carrying the union of its segments' kinds: this module names
what one segment does (deletes or overwrites, sends over the network),
``classify`` owns the safe allowlist and the union.
"""

import shlex
from collections.abc import Callable
from typing import Literal

type ShellKind = Literal["safe", "run_commands", "delete", "send", "always_ask", "refused"]

_DELETE_COMMANDS = frozenset({"rm", "rmdir", "unlink", "shred", "srm", "trash", "truncate"})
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

#: ``find`` primaries that run a command per match; with ``rm`` after
#: them the find deletes (review-424-r2).
_FIND_RUN_PRIMARIES = frozenset({"-exec", "-execdir", "-ok", "-okdir"})

#: git global options whose value is the next word; the subcommand
#: follows them (``git -C repo rm``, review-424-r3).
_GIT_VALUE_OPTIONS = frozenset(
    {
        "-C",
        "--git-dir",
        "--work-tree",
        "--namespace",
        "--super-prefix",
        "--config-env",
        "--exec-path",
    }
)

#: Redirect operators that write a file (``> f`` truncates it).
_WRITE_REDIRECTS = frozenset({">", ">>", ">|", "<>", "&>", "&>>", ">&"})
#: Redirect targets that write nothing the owner keeps.
_HARMLESS_TARGETS = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr", "-"})


def redirect_writes(segment: list[str]) -> bool:
    """Whether a segment redirects into a file, truncating or appending.

    ``ls 2>/dev/null`` and ``echo x >&2`` write nothing kept and stay
    out of Delete (review-424-r4).
    """
    for index, word in enumerate(segment[:-1]):
        if word not in _WRITE_REDIRECTS:
            continue
        target = segment[index + 1]
        if target in _HARMLESS_TARGETS or target.isdigit():
            continue
        return True
    return False


def find_kinds(
    arguments: list[str], classify_line: Callable[[str], frozenset[ShellKind]]
) -> set[ShellKind]:
    """The kinds a ``find`` call carries: ``-delete``, plus whatever
    each ``-exec``/``-ok`` inner command does, read as a line of its
    own so ``-exec sh -c 'rm x; sudo ls'`` refuses like the payload
    (review-424-r5; r3 read only the inner command word)."""
    kinds: set[ShellKind] = set()
    if "-delete" in arguments:
        kinds.add("delete")
    for index, argument in enumerate(arguments):
        if argument not in _FIND_RUN_PRIMARIES:
            continue
        inner: list[str] = []
        for word in arguments[index + 1 :]:
            if word in ("+", ";"):
                break
            inner.append(word)
        if inner:
            kinds |= classify_line(shlex.join(inner))
    return kinds


def _sed_deletes(arguments: list[str]) -> bool:
    """``sed -i`` edits in place: a destructive write (review-424-r4),
    in any flag order: ``sed s/a/b/ -i f`` still edits ``f`` in place
    where getopt permutes (review-424-r5)."""
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        index += 1
        if argument == "--":
            return False
        if argument.startswith("--in-place"):
            return True
        if not argument.startswith("-") or argument == "-" or argument.startswith("--"):
            continue
        # The script itself may carry an ``i``; only a flag cluster
        # counts, and ``-e``/``-f`` take the rest of the cluster or
        # the next word as script/file, which is not a flag.
        letters = argument[1:]
        head = letters.split("e")[0].split("f")[0]
        if "i" in head:
            return True
        if ("e" in letters or "f" in letters) and letters[-1] in "ef":
            index += 1  # the script/file word that follows
    return False


def _perl_deletes(arguments: list[str]) -> bool:
    """``perl -pi``/``perl -i`` edits in place (review-424-r5).
    Switches may follow an ``-e`` script; a script file positional
    ends the scan, so ``perl script.pl -i`` passes ``-i`` to the
    script and does not count."""
    seen_script = False
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        index += 1
        if argument == "--":
            return False
        if not argument.startswith("-") or argument == "-":
            if not seen_script:
                return False
            continue
        letters = argument[1:]
        # Switches taking a value (``-Mstrict``, ``-Ilib``, ``-e``)
        # end the cluster: an ``i`` inside their value is not ``-i``.
        head = letters
        for switch in "eMmIxDF":
            head = head.split(switch)[0]
        if "i" in head:
            return True
        if "e" in letters:
            seen_script = True
            if letters[-1] == "e":
                index += 1  # the script word that follows
    return False


def is_delete(name: str, arguments: list[str]) -> bool:
    if name in _DELETE_COMMANDS:
        return True
    if name == "sed":
        return _sed_deletes(arguments)
    return name == "perl" and _perl_deletes(arguments)


#: curl long flags that send; the ``--data-*``/``--form-*`` families
#: send under every suffix, and ``--config`` can carry any of them.
_CURL_SEND_LONG = (
    "--data",
    "--form",
    "--upload",
    "--json",
    "--request",
    "--config",
    # ``--variable``/``--expand-*`` build values (a token, a header)
    # into the request, so they send like the flags they feed (r5).
    "--variable",
    "--expand",
)
#: curl long flags whose value sends when it reads a file (``@file``).
_CURL_FILE_VALUE_LONG = ("--header", "--cookie")
#: curl short flags that send; each takes a value, so the rest of its
#: cluster is that value, not more flags.
_CURL_SEND_SHORT = frozenset("dFTXK")
#: curl short flags whose value sends when it reads a file.
_CURL_FILE_VALUE_SHORT = frozenset("Hb")
#: curl short flags taking a value that does not itself send.
_CURL_VALUE_SHORT = frozenset("oOwucDEmPQrUAexyYz")


def _curl_sends(arguments: list[str]) -> bool:
    for index, argument in enumerate(arguments):
        if argument.startswith("--"):
            name, _, value = argument.partition("=")
            if any(
                name == flag or name.startswith(flag + "-") or name.startswith(flag + "=")
                for flag in _CURL_SEND_LONG
            ):
                return True
            if name in _CURL_FILE_VALUE_LONG or name == "--url-query":
                value = value or (arguments[index + 1] if index + 1 < len(arguments) else "")
                if value.startswith("@") or (name == "--url-query" and "@" in value):
                    return True
            continue
        if not argument.startswith("-") or argument == "-":
            continue
        letters = argument[1:]
        for position, letter in enumerate(letters):
            if letter in _CURL_SEND_SHORT:
                return True
            if letter in _CURL_FILE_VALUE_SHORT:
                value = letters[position + 1 :] or (
                    arguments[index + 1] if index + 1 < len(arguments) else ""
                )
                if value.startswith("@"):
                    return True
                break
            if letter in _CURL_VALUE_SHORT:
                break
    return False


def _wget_sends(arguments: list[str]) -> bool:
    """``wget`` sends with a request body or a writing method:
    ``--post-*``, ``--body-*`` and ``--method=POST`` (review-424-r5)."""
    for index, argument in enumerate(arguments):
        if argument.startswith(("--post-data", "--post-file", "--body-")):
            return True
        name, separator, value = argument.partition("=")
        if name == "--method":
            method = value if separator else _next(arguments, index)
            if method.upper() not in ("", "GET", "HEAD"):
                return True
    return False


def _next(arguments: list[str], index: int) -> str:
    return arguments[index + 1] if index + 1 < len(arguments) else ""


def is_send(name: str, arguments: list[str]) -> bool:
    if name in _SEND_COMMANDS:
        return True
    if name == "curl":
        return _curl_sends(arguments)
    if name == "wget":
        return _wget_sends(arguments)
    return name == "rsync" and any(":" in argument for argument in arguments)


def _git_parse(arguments: list[str]) -> tuple[dict[str, str], str, list[str]]:
    """A git call's ``-c`` configs, subcommand and the rest."""
    configs: dict[str, str] = {}
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "--":
            index += 1
            break
        if not argument.startswith("-") or argument == "-":
            break
        if argument == "-c" and index + 1 < len(arguments):
            key, _, value = arguments[index + 1].partition("=")
            configs[key] = value
            index += 2
        elif argument.startswith("-c") and len(argument) > 2:
            key, _, value = argument[2:].partition("=")
            configs[key] = value
            index += 1
        elif argument in _GIT_VALUE_OPTIONS:
            index += 2
        elif "=" in argument and argument.split("=", 1)[0] in _GIT_VALUE_OPTIONS:
            index += 1
        else:
            index += 1
    if index >= len(arguments):
        return configs, "", []
    return configs, arguments[index], arguments[index + 1 :]


def _git_subcommand_kinds(
    configs: dict[str, str],
    subcommand: str,
    rest: list[str],
    classify_line: Callable[[str], frozenset[ShellKind]],
    seen: frozenset[str],
) -> set[ShellKind]:
    if subcommand in ("clean", "rm"):
        return {"delete"}
    if subcommand == "push":
        return {"send"}
    if subcommand == "reset" and any(argument.startswith("--har") for argument in rest):
        # ``git reset --hard`` discards work: Delete (review-424-r4).
        return {"delete"}
    alias = configs.get(f"alias.{subcommand}")
    if alias is None or subcommand in seen:
        return set()
    if alias.startswith("!"):
        # ``git -c alias.x='!rm x' x`` runs the shell line (r4), with
        # the call's trailing arguments appended, as git appends
        # them: ``alias.a='!sort' a -o victim in`` writes victim
        # (review-424-r5). Rest is appended raw, so a
        # trailing redirect or separator over-refuses rather than leaks.
        line = alias[1:]
        if rest:
            joined = " ".join(rest)
            line = f"{line} {joined}" if line.strip() else joined
        return set(classify_line(line))
    try:
        expanded = shlex.split(alias)
    except ValueError:
        return set()
    if not expanded:
        return set()
    return _git_subcommand_kinds(
        configs, expanded[0], expanded[1:] + rest, classify_line, seen | {subcommand}
    )


def git_kinds(
    arguments: list[str], classify_line: Callable[[str], frozenset[ShellKind]]
) -> set[ShellKind]:
    """The kinds a git call carries, ``-c alias.…`` expansion included:
    ``git -c alias.p=push p`` sends, an uncalled alias does nothing."""
    configs, subcommand, rest = _git_parse(arguments)
    if not subcommand:
        return set()
    return _git_subcommand_kinds(configs, subcommand, rest, classify_line, frozenset())
