"""Hide the values of names that say they hold a session, a key or a password.

Ported from Dot's ``src/dotagent/browser/network.py`` at commit
``c72dfdb3e`` (``SECRET_NAME``, ``_TEXT_SECRET``, ``hidden_address``,
``_hidden_json``, ``hidden_text``): the same word list and the same
replacement, so a console line, a background call's address and its JSON
read the same way a Dot run read them.

Max has no mode that shows a run everything it reads, so every reader that
shows page text hides these values: nothing here takes a flag.
"""

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from maxd.json_types import JsonValue

#: Words of a JSON key, an attribute name or an address parameter whose value is
#: a session, a key or a password.
SECRET_NAME: re.Pattern[str] = re.compile(
    r"token|secret|passw|session|cookie|csrf|xsrf|authori[sz]ation|api[_-]?key"
    r"|private[_-]?key|signature|credential",
    re.IGNORECASE,
)
#: What a hidden value reads as.
HIDDEN: str = "[hidden]"
#: A secret's name and its value in text that is no JSON (``access_token=…``, a
#: line of key and value). The name is taken whole from its start, so a long run
#: of letters is read once and not again from each of its letters.
_TEXT_SECRET: re.Pattern[str] = re.compile(
    r"""(["']?)(?<![\w.-])(?=[\w.-]*?(?:token|secret|passw|session|cookie|csrf|xsrf"""
    r"""|authori[sz]ation|api[_-]?key|private[_-]?key|signature|credential))"""
    r"""([\w.-]+)\1(\s*[:=]\s*)("[^"]*"|'[^']*'|[^\s&,;"']+)""",
    re.IGNORECASE,
)


def hidden_address(url: str) -> str:
    """``url`` with the value of each parameter whose name says it is a secret hidden."""
    parts = urlsplit(url)
    if not parts.query:
        return url
    pairs: list[tuple[str, str]] = [
        (name, HIDDEN if SECRET_NAME.search(name) else value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit(parts._replace(query=urlencode(pairs, safe="[]")))


def hidden_json(value: JsonValue) -> JsonValue:
    """``value`` with the value of every key whose name is a secret hidden, at any
    depth, and every text in it masked as other text is."""
    if isinstance(value, dict):
        return {
            key: HIDDEN if SECRET_NAME.search(key) else hidden_json(inner)
            for key, inner in value.items()
        }
    if isinstance(value, list):
        return [hidden_json(inner) for inner in value]
    if isinstance(value, str):
        return hidden_text(value)
    return value


def hidden_text(text: str) -> str:
    """``text`` with the value of every secret name in it replaced by :data:`HIDDEN`."""
    return _TEXT_SECRET.sub(rf"\1\2\1\3{HIDDEN}", text)
