"""The startup guard against Playwright debug logging (task 310, docs/vault.md).

A vault secret travels through the browser. Playwright's debug output can
print the protocol messages that carry it, and maxd's stdout lands in
agent.log, so maxd refuses to start while that output is on. The driver
is a Node process inheriting maxd's environment, so NODE_OPTIONS asking
for the Node inspector refuses too (task 359): the inspector can read
the same protocol messages out of the driver process.
"""

import os
import re

#: The DEBUG namespace that turns on Playwright's password logging.
_DEBUG_PASSWORD_NAMESPACE = "pw:"

#: A made-up Playwright namespace: no real logger uses it, so a
#: DEBUG pattern that enables it can only be a broad one (``pw:*``,
#: ``*``) that would also enable a future real ``pw:`` namespace
#: the fixed list below does not know yet. Disabling every known
#: namespace one by one must not smuggle such a pattern past the
#: guard, so the probe is tested alongside the known ones.
_DEBUG_PROBE_NAMESPACE = "pw:__unknown__"

#: Playwright's debug namespaces (from the installed driver): any of
#: these enabled by DEBUG turns on logging that can carry a filled
#: secret, so maxd refuses to start with them on.
_DEBUG_PASSWORD_NAMESPACES = (
    "pw:",
    "pw:adb",
    "pw:android",
    "pw:api",
    "pw:browser",
    "pw:channel",
    "pw:cli",
    "pw:dispatcher",
    "pw:electron",
    "pw:frame",
    "pw:headless",
    "pw:mcp",
    "pw:page",
    "pw:protocol",
    "pw:server",
    "pw:tools",
)


def _debug_glob(pattern: str) -> "re.Pattern[str]":
    """A ``debug`` package pattern as a regex: ``*`` matches anything, the rest literal."""
    return re.compile("^" + re.escape(pattern).replace(r"\*", ".*?") + "$")


def debug_enables_password_logging() -> bool:
    """Whether DEBUG (or PWDEBUG) asks for Playwright password logging.

    Playwright's debug logging can print request data, and a vault
    secret travels through the browser, so maxd never starts with it
    on. DEBUG is parsed the way the ``debug`` package parses it:
    comma- or space-separated patterns, a leading ``-`` disables; a
    namespace is on when an enable pattern matches it and no disable
    pattern does. So ``*``, ``pw*`` and ``*,-foo`` all refuse, while
    ``*,-pw:*`` allows. A made-up ``pw:`` namespace is tested too,
    so a broad pattern that would enable a future namespace the
    fixed list does not know still refuses. Any non-empty PWDEBUG
    refuses too, and so does DEBUGP when present, even empty: it
    makes Playwright's transport print every protocol message, and
    the fill's callFunctionOn argument is the secret; stdout lands
    in agent.log. NODE_OPTIONS carrying an ``--inspect`` flag refuses
    the same way (task 359): the Playwright driver is a Node process
    inheriting this environment, and its inspector can read the
    protocol messages that carry a filled secret.
    """
    if "DEBUGP" in os.environ:
        return True
    if _node_options_enables_inspector():
        return True
    if os.environ.get("PWDEBUG", "").strip():
        return True
    enables: list[str] = []
    disables: list[str] = []
    for token in re.split(r"[\s,]+", os.environ.get("DEBUG", "")):
        if not token:
            continue
        if token.startswith("-"):
            disables.append(token[1:])
        else:
            enables.append(token)
    if not enables:
        return False
    for namespace in (*_DEBUG_PASSWORD_NAMESPACES, _DEBUG_PROBE_NAMESPACE):
        enabled = any(_debug_glob(pattern).match(namespace) for pattern in enables)
        skipped = any(_debug_glob(pattern).match(namespace) for pattern in disables)
        if enabled and not skipped:
            return True
    return False


def _node_options_enables_inspector() -> bool:
    """Whether NODE_OPTIONS asks Node for its inspector.

    ``--inspect``, ``--inspect=<host:port>``, ``--inspect-brk`` and
    ``--inspect-port`` all open it; NODE_OPTIONS is a space-separated
    flag list, so each token is judged on its own and a path that
    merely contains the word (``--require=./inspect.js``) allows.
    """
    # Node's NODE_OPTIONS parser drops every '"' in a token and reads
    # \x as x inside quotes, so '--ins"pect"' and '"--insp\ect"' reach
    # it as --inspect (review-516-r2): judge each token with every
    # quote and backslash removed.
    return any(
        _unquoted(token).startswith("--inspect")
        for token in os.environ.get("NODE_OPTIONS", "").split()
    )


def _unquoted(token: str) -> str:
    """``token`` with every quote and backslash removed, as Node reads a flag name."""
    return token.translate(str.maketrans("", "", "\"'\\"))
