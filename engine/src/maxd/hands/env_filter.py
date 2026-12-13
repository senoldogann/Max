"""The environment a shell command gets: the login environment, filtered.

Ported from Dot's ``tools/env_filter.py`` (commit f220a1e) and its
``child_env``. Every ``MAX_*`` variable is dropped by prefix (the CLI's
``MAX_LOCAL_MCP_TOKEN`` among them: a command holding it could call Max's
own MCP). A name that says it holds a secret is dropped by Dot's name
filter, and an address whose value carries a password too. Fixed values
make every command non-interactive.

Names are read without regard to case. A word is a part of the name
between signs (``GH_PAT`` has the word ``PAT``, ``PATH`` has not); the
longer parts count anywhere in it.
"""

import re
from collections.abc import Mapping

#: Max's own variables, dropped whatever their name says.
MAX_PREFIX = "MAX_"

#: Set on every command, over whatever the login environment says.
FIXED_ENV: Mapping[str, str] = {
    "TERM": "dumb",
    "NO_COLOR": "1",
    "PAGER": "cat",
    "GIT_PAGER": "cat",
    "GIT_TERMINAL_PROMPT": "0",
    "HOMEBREW_NO_AUTO_UPDATE": "1",
    "PYTHONUNBUFFERED": "1",
}

#: A name holding one of these anywhere is a secret's.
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
_STRONG_WORDS: frozenset[str] = frozenset({"DSN"})
#: Parts that harmless names share too (``SSH_AUTH_SOCK``): a secret's
#: unless the name is allowed or the part sits in an allowed prefix.
_WEAK_PARTS: tuple[str, ...] = ("KEY", "AUTH", "SESSION")
_WEAK_WORDS: frozenset[str] = frozenset({"PASS", "PAT", "PWD"})
_KEY_ENDINGS: tuple[str, ...] = ("_SK", "_PK")
_ADDRESS_NAMES: frozenset[str] = frozenset(
    {"DATABASE_URL", "REDIS_URL", "MONGODB_URI", "AMQP_URL", "CELERY_BROKER_URL"}
)
_ADDRESS_ENDINGS: tuple[str, ...] = ("_URL", "_URI", "_PROXY")
_PASSWORD_IN_ADDRESS: re.Pattern[str] = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]*:[^/\s@]+@")
_WORD_SIGNS: re.Pattern[str] = re.compile(r"[^A-Z0-9]+")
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
#: A prefix excuses only the weak part it holds; what follows is read
#: as any name is (``KEYCHAIN_PASS`` still goes).
_ALLOWED_PREFIXES: tuple[str, ...] = ("XDG_SESSION_", "KEYCHAIN", "GIT_AUTHOR_", "HOMEBREW_NO_")


def _unexcused(name: str) -> str:
    """What of the upper-cased ``name`` is read for weak parts and words."""
    if name in _ALLOWED_NAMES:
        return ""
    for prefix in _ALLOWED_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix) :]
    return name


def _words(text: str) -> frozenset[str]:
    return frozenset(part for part in _WORD_SIGNS.split(text) if part)


def hides_secret(name: str, value: str) -> bool:
    """Whether the variable ``name`` with ``value`` is held back from a command.

    Its name says it holds a secret (a token, key, password, cookie,
    session, authorization, webhook, DSN, secret or private key), or it is
    a service address that carries a password. A short list of ordinary
    names (``SSH_AUTH_SOCK``, ``PATH``, ``PWD``…) is kept unless it also
    holds a strong part.
    """
    upper = name.upper()
    if any(part in upper for part in _STRONG_PARTS) or not _STRONG_WORDS.isdisjoint(_words(upper)):
        return True
    rest = _unexcused(upper)
    if any(part in rest for part in _WEAK_PARTS) or rest.endswith(_KEY_ENDINGS):
        return True
    if not _WEAK_WORDS.isdisjoint(_words(rest)):
        return True
    if upper in _ADDRESS_NAMES:
        return True
    return upper.endswith(_ADDRESS_ENDINGS) and _PASSWORD_IN_ADDRESS.search(value) is not None


def dropped(name: str, value: str) -> bool:
    """Whether ``name`` stays out of a command's environment."""
    return name.upper().startswith(MAX_PREFIX) or hides_secret(name, value)


def child_env(login_env: Mapping[str, str]) -> dict[str, str]:
    """The login environment without what :func:`dropped` holds back, plus :data:`FIXED_ENV`."""
    kept = {name: value for name, value in login_env.items() if not dropped(name, value)}
    return {**kept, **FIXED_ENV}


#: The shortest value the output is masked against.
MIN_MASKED_CHARS = 8


def held_back_values(environments: tuple[Mapping[str, str], ...]) -> frozenset[str]:
    """The values every dropped variable of ``environments`` carries.

    They are the known secrets a command's output is masked against: a
    command can still print one it read from a file. Short values are left
    out, since masking ``1`` or ``yes`` would garble ordinary output.
    """
    return frozenset(
        value
        for env in environments
        for name, value in env.items()
        if len(value) >= MIN_MASKED_CHARS and dropped(name, value)
    )


def mask_secrets(text: str, secrets: frozenset[str]) -> str:
    """``text`` with every known secret replaced by ``[redacted]``, longest first."""
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(secret, "[redacted]")
    return text
