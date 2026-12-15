"""Which login-environment variables a shell command is not given.

Ported from Dot (github.com/senoldogann/Dot at f220a1e,
``tools/env_filter.py``): a variable whose name or value says it holds a
secret is held back. Max adds one rule of its own (hands.md): every
``MAX_*`` variable is dropped by prefix, so the engine's own settings and
the local MCP token never reach a command. Fixed values keep tools
non-interactive. Pure functions; the login environment is captured by
the runner.
"""

import re
from collections.abc import Mapping

# A name that holds one of these anywhere is a secret's.
_STRONG_PARTS: tuple[str, ...] = (
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "CREDENTIAL",
    "COOKIE",
    "NETRC",
    "BEARER",
    "WEBHOOK",
)
# Words of a name (parts between underscores and other signs) that name a
# secret as well.
_STRONG_WORDS: frozenset[str] = frozenset({"DSN"})
# A name that holds one of these anywhere is a secret's unless it is one
# of _ALLOWED_NAMES or starts with one of _ALLOWED_PREFIXES: they are in
# the names of harmless variables too (SSH_AUTH_SOCK, XDG_SESSION_TYPE).
_WEAK_PARTS: tuple[str, ...] = ("KEY", "AUTH", "SESSION")
# Words of a name that name a secret unless the name is allowed: PASS,
# PAT (a personal access token; PATH is another word) and PWD (a
# password; the working folder's PWD and OLDPWD are allowed).
_WEAK_WORDS: frozenset[str] = frozenset({"PASS", "PAT", "PWD"})
# What a name ends with when it is a secret key or a private key.
_KEY_ENDINGS: tuple[str, ...] = ("_SK", "_PK")
# The names of an address that carries a service password as a rule.
_ADDRESS_NAMES: frozenset[str] = frozenset(
    {"DATABASE_URL", "REDIS_URL", "MONGODB_URI", "AMQP_URL", "CELERY_BROKER_URL"}
)
# The names of an address of which the value decides: one with a user and
# a password in it is a secret (a proxy's address, HTTPS_PROXY, is where
# a password in an address shows up most).
_ADDRESS_ENDINGS: tuple[str, ...] = ("_URL", "_URI", "_PROXY")
_PASSWORD_IN_ADDRESS = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]*:[^/\s@]+@")
_WORD_SIGNS = re.compile(r"[^A-Z0-9]+")
# The names that hold a weak part and are the ordinary variables of a Mac
# and its tools: the SSH agent socket, terminal sessions, the working
# folder. A strong part in the name still hides it (KEYCHAIN_PASSWORD).
_ALLOWED_NAMES: frozenset[str] = frozenset(
    {
        "SSH_AUTH_SOCK",
        "TERM_SESSION_ID",
        "ITERM_SESSION_ID",
        "SECURITYSESSIONID",
        "GPG_TTY",
        "PATH",
        "PWD",
        "OLDPWD",
    }
)
# A prefix excuses only the weak part it holds (KEYCHAIN has KEY,
# XDG_SESSION_ has SESSION, GIT_AUTHOR_ has AUTH): what follows it is
# read as any name is, so KEYCHAIN_PASS and GIT_AUTHOR_KEY go.
_ALLOWED_PREFIXES: tuple[str, ...] = ("XDG_SESSION_", "KEYCHAIN", "GIT_AUTHOR_", "HOMEBREW_NO_")

#: Set on every command, whatever the login environment held.
FIXED_ENV: dict[str, str] = {
    "TERM": "dumb",
    "PAGER": "cat",
    "GIT_TERMINAL_PROMPT": "0",
}

#: A dropped value shorter than this is not masked in output: masking a
#: two-letter value would redact half the alphabet of ordinary output.
MIN_MASKED_SECRET_CHARS = 8


def _unexcused(name: str) -> str:
    """What of ``name`` is read for the weak parts and words: nothing of
    an allowed name, what follows an allowed prefix, else the whole."""
    if name in _ALLOWED_NAMES:
        return ""
    for prefix in _ALLOWED_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix) :]
    return name


def hides_secret(name: str, value: str) -> bool:
    """Whether the variable is held back from a command's environment:
    its name says it holds a secret, or it is a service address carrying
    a password. The value is never kept or logged."""
    upper = name.upper()
    words = frozenset(part for part in _WORD_SIGNS.split(upper) if part)
    if any(part in upper for part in _STRONG_PARTS) or not _STRONG_WORDS.isdisjoint(words):
        return True
    rest = _unexcused(upper)
    if any(part in rest for part in _WEAK_PARTS) or rest.endswith(_KEY_ENDINGS):
        return True
    if not _WEAK_WORDS.isdisjoint(part for part in _WORD_SIGNS.split(rest) if part):
        return True
    if upper in _ADDRESS_NAMES:
        return True
    return upper.endswith(_ADDRESS_ENDINGS) and _PASSWORD_IN_ADDRESS.search(value) is not None


def _dropped(name: str, value: str) -> bool:
    return name.upper().startswith("MAX_") or hides_secret(name, value)


def child_env(login_env: Mapping[str, str]) -> dict[str, str]:
    """The environment a command runs with: the login environment minus
    every ``MAX_*`` variable and every secret-looking one, plus the fixed
    non-interactive values."""
    kept = {name: value for name, value in login_env.items() if not _dropped(name, value)}
    return {**kept, **FIXED_ENV}


#: The only PATH a safe command gets: the system folders, so a
#: ``cat`` earlier on the owner's PATH (``~/bin/cat``) never stands in
#: for the reader the classification allowed (task 589).
SAFE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


def safe_env(env: Mapping[str, str]) -> dict[str, str]:
    """A command environment with PATH pinned to :data:`SAFE_PATH`."""
    return {**env, "PATH": SAFE_PATH}


def secret_values(login_env: Mapping[str, str]) -> tuple[str, ...]:
    """The dropped values worth masking if a command prints them, longest
    first so a value containing another is masked whole."""
    values = {
        value
        for name, value in login_env.items()
        if _dropped(name, value) and len(value) >= MIN_MASKED_SECRET_CHARS
    }
    return tuple(sorted(values, key=len, reverse=True))


def mask_secrets(text: str, secrets: tuple[str, ...]) -> str:
    """``text`` with every known secret value replaced by a marker."""
    for secret in secrets:
        text = text.replace(secret, "[secret hidden]")
    return text
