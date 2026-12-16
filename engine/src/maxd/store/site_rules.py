"""Per-site Web rules in the permission policy (task 246, item 3).

"Always allow this site" stores one narrow rule: this scheme and exact
host may browse without a card. Web only (``web_browsing`` alone, so
payment/send/delete/system/SOUL steps still ask or block, a Web Block
still refuses); exact punycoded host, no wildcard/suffix match; public
DNS names and default port only; fills/uploads/extensions never offered.
"""

import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast
from urllib.parse import urlsplit

import idna

from maxd.local_network import is_local_url

SITE_RULE_CATEGORY = "web_browsing"
#: The ``GET /v1/version`` feature naming this offer (task 246). The
#: engine lists it and sends the optional offer field, but creation
#: stays gated off until the apps ship the card option together with
#: the Permissions list/remove surface: no unseen rule can be created
#: before the owner can see and remove it. Flip with that UI slice.
ALWAYS_ALLOW_SITE_ENABLED = False
_DEFAULT_PORTS = {"http": 80, "https": 443}
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
#: Allowlist, never a denylist: a new tool is not offered a rule until
#: it is named here. Fills, uploads, extension loads, saved-action
#: replay and the fixed-endpoint readers (search, video, flights) are
#: absent on purpose.
_OFFERED_TOOLS = frozenset(
    {
        "browser_navigate",
        "browser_act",
        "browser_look",
        "browser_find",
        "browser_screenshot",
        "browser_extract",
        "browser_links",
        "browser_history",
        "browser_tabs",
        "web_fetch",
    }
)


@dataclass(frozen=True, slots=True)
class SiteRule:
    """One stored rule: Web browsing on this scheme and exact host."""

    scheme: str
    host: str


def idna_host(host: str) -> str | None:
    """``host`` as UTS #46 non-transitional IDNA (``faß.de`` stays
    distinct from ``fass.de``), or None when it does not encode."""
    try:
        return idna.encode(host.strip().removesuffix("."), uts46=True).decode("ascii").lower()
    except (idna.IDNAError, UnicodeError):
        return None


def _valid_host(host: str) -> str | None:
    """``host`` punycoded and lowercased, or None when it may not be ruled."""
    encoded = idna_host(host)
    if encoded is None:
        return None
    # A name UTS #46 maps onto plain ASCII (``ﬀ.com`` -> ``ff.com``)
    # would collide with that ASCII name's rule; never rule it.
    if not host.isascii() and "xn--" not in encoded:
        return None
    labels = encoded.split(".")
    if len(labels) < 2 or len(encoded) > 253 or labels[-1].isdigit():
        return None
    if not all(_LABEL.match(label) for label in labels):
        return None
    return None if is_local_url(f"https://{encoded}/") else encoded


def normalize_site(scheme: object, host: object) -> SiteRule | None:
    """Revalidate a stored or client-supplied rule; None when it is not one."""
    if not isinstance(scheme, str) or not isinstance(host, str):
        return None
    scheme = scheme.lower()
    valid = _valid_host(host) if scheme in _DEFAULT_PORTS else None
    return SiteRule(scheme, valid) if valid is not None else None


def site_rule_for(
    tool: str,
    categories: tuple[str, ...],
    url: str,
    *,
    local_network: bool = False,
) -> SiteRule | None:
    """The rule this step could be offered or matched by, or None.

    One check gates the card offer, the decide-time write and the match.
    """
    if not ALWAYS_ALLOW_SITE_ENABLED or local_network or is_local_url(url):
        return None
    if categories != (SITE_RULE_CATEGORY,) or tool not in _OFFERED_TOOLS:
        return None
    try:
        split = urlsplit(url)
        port = split.port
    except ValueError:
        return None
    scheme = split.scheme.lower()
    if scheme not in _DEFAULT_PORTS or split.username or split.password:
        return None
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        return None
    return normalize_site(scheme, split.hostname) if split.hostname else None


def stored_offer(
    tool: str, categories: tuple[str, ...], target: Mapping[str, object]
) -> SiteRule | None:
    """The offer a stored card carries, revalidated; None when it has none.

    The decide-time write and the wire offer both read this, so they
    cannot drift: the stored scheme/host must still be eligible for
    the stored tool and categories, the offer host must equal the
    host the card details showed, and a card whose page was served
    locally keeps that fact through revalidation.
    """
    offer = target.get("site_rule")
    if not isinstance(offer, dict):
        return None
    fields = cast("Mapping[str, object]", offer)
    rule = normalize_site(fields.get("scheme"), fields.get("host"))
    if rule is None or target.get("host") != rule.host:
        return None
    local = target.get("local_network") is True
    checked = site_rule_for(tool, categories, f"{rule.scheme}://{rule.host}/", local_network=local)
    return rule if checked == rule else None


def _change(connection: sqlite3.Connection, sql: str, params: tuple[str, ...]) -> bool:
    """One rule write in the caller's transaction, bumping the revision."""
    if connection.execute(sql, params).rowcount != 1:
        return False
    connection.execute("UPDATE permission_policy SET revision = revision + 1 WHERE id = 1")
    return True


def add_site_rule(connection: sqlite3.Connection, rule: SiteRule, now: str) -> bool:
    """Store ``rule``; True when it is new."""
    sql = "INSERT OR IGNORE INTO permission_site_rules VALUES (?, ?, ?, ?)"
    return _change(connection, sql, (SITE_RULE_CATEGORY, rule.scheme, rule.host, now))


def remove_site_rule(connection: sqlite3.Connection, rule: SiteRule) -> bool:
    """Delete ``rule``; True when one went. Rows match by their
    normalised form, the form the policy read lists, so a row stored
    in another case or encoding is removable as listed."""
    rows = connection.execute(
        "SELECT scheme, host FROM permission_site_rules WHERE category = ?",
        (SITE_RULE_CATEGORY,),
    ).fetchall()
    stored = [(scheme, host) for scheme, host in rows if normalize_site(scheme, host) == rule]
    if not stored:
        return False
    for scheme, host in stored:
        connection.execute(
            "DELETE FROM permission_site_rules WHERE category = ? AND scheme = ? AND host = ?",
            (SITE_RULE_CATEGORY, scheme, host),
        )
    connection.execute("UPDATE permission_policy SET revision = revision + 1 WHERE id = 1")
    return True


def list_site_rules(connection: sqlite3.Connection) -> tuple[SiteRule, ...]:
    rows = connection.execute(
        "SELECT scheme, host FROM permission_site_rules WHERE category = ? ORDER BY host, scheme",
        (SITE_RULE_CATEGORY,),
    ).fetchall()
    rules = (normalize_site(scheme, host) for scheme, host in rows)
    return tuple(dict.fromkeys(rule for rule in rules if rule is not None))
