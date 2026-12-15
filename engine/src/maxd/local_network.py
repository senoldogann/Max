"""Whether a URL or an address points into the owner's own network.

Pure functions. Browsing a router, a LAN admin panel or a service on the
Mac itself is a change to the owner's system, not ordinary web browsing,
so the gate puts it under System settings (task 203). A host is local
when it is an IP literal that is not globally routable (loopback,
RFC 1918, link-local, shared CGNAT space such as a tailnet, unique local
IPv6, unspecified), a ``localhost`` name, an mDNS or private-use suffix,
or a single label that only an intranet resolver can answer.

Chrome canonicalizes hosts before it connects, so ``2130706433``,
``0x7f.1``, ``127.1`` and ``127.0.0.%31`` all reach 127.0.0.1. The host
is parsed the way the URL standard (WHATWG) parses it, so none of those
spellings passes as a public name. A public name that a resolver answers
with a private address is not visible here; the browser driver reports
the address a page was served from for that case.
"""

import ipaddress
import unicodedata
from urllib.parse import unquote, urlsplit

from maxd.net.addresses import browser_host

type IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

#: Name suffixes that only resolve inside the owner's network.
_LOCAL_SUFFIXES: tuple[str, ...] = (
    ".localhost",
    ".local",
    ".lan",
    ".home",
    ".corp",
    ".internal",
    ".intranet",
    ".home.arpa",
    # Special-use, never a public DNS name (task 246): a rule or a
    # plain Web card must never treat an onion service as a site.
    ".onion",
)
#: Full stops that IDNA maps to "." before Chrome resolves a host (ideographic,
#: fullwidth and halfwidth ideographic).
_FULL_STOPS = str.maketrans(dict.fromkeys((chr(0x3002), chr(0xFF0E), chr(0xFF61)), "."))
_DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443}


def _ipv4_part(part: str) -> int | None:
    """One dotted part as the URL standard reads it: 0x hex, 0 octal, else decimal."""
    if part[:2].lower() == "0x":
        digits, base = part[2:], 16
    elif len(part) > 1 and part.startswith("0"):
        digits, base = part[1:], 8
    else:
        digits, base = part, 10
    if digits == "":
        return 0
    try:
        return int(digits, base) if digits.isascii() and digits.isalnum() else None
    except ValueError:
        return None


def _ends_in_number(host: str) -> bool:
    """The URL standard's test for a host it must parse as IPv4."""
    parts = host.split(".")
    if parts[-1] == "" and len(parts) > 1:
        parts.pop()
    last = parts[-1]
    if last != "" and last.isascii() and last.isdigit():
        return True
    return last[:2].lower() == "0x" and all(char in "0123456789abcdef" for char in last[2:])


def _parse_ipv4(host: str) -> ipaddress.IPv4Address | None:
    """``host`` as the URL standard's IPv4 parser reads it, or ``None`` when invalid."""
    parts = host.split(".")
    if parts[-1] == "" and len(parts) > 1:
        parts.pop()
    if len(parts) > 4 or "" in parts:
        return None
    numbers = [_ipv4_part(part) for part in parts]
    if any(number is None for number in numbers):
        return None
    values = [number for number in numbers if number is not None]
    if any(value > 255 for value in values[:-1]) or values[-1] >= 256 ** (5 - len(values)):
        return None
    total = values[-1] + sum(value * 256 ** (3 - index) for index, value in enumerate(values[:-1]))
    return ipaddress.IPv4Address(total)


def canonical_host(url: str) -> str | None:
    """The host Chrome connects to for ``url``, lowercased, or ``None`` without one."""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    if not host:
        return None
    try:
        return browser_host(unquote(host))
    except (UnicodeError, ValueError):
        # A host the browser fold cannot read keeps the old NFKC spelling:
        # the local rules below still judge what they can see.
        folded = unicodedata.normalize("NFKC", unquote(host)).translate(_FULL_STOPS).casefold()
        return folded.removesuffix(".") if folded != "." else folded


def _address(host: str) -> IPAddress | None:
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def is_local_address(address: str) -> bool:
    """Whether an IP address (as a driver reports it) is not globally routable."""
    parsed = _address(address.strip("[]"))
    return parsed is not None and not parsed.is_global


def is_local_host(host: str) -> bool:
    """Whether a canonical host (see ``canonical_host``) is in the owner's network."""
    if host.startswith("[") or ":" in host:
        return is_local_address(host)
    if _ends_in_number(host):
        address = _parse_ipv4(host)
        # A host Chrome must read as IPv4 but cannot is refused there; it is
        # never treated as a public name here.
        return address is None or not address.is_global
    if host == "localhost" or "." not in host:
        return True
    return host.endswith(_LOCAL_SUFFIXES)


def is_local_url(url: str) -> bool:
    """Whether ``url`` points at the owner's own network or the Mac itself."""
    host = canonical_host(url)
    return host is not None and is_local_host(host)


def is_engine_url(url: str, engine_ports: frozenset[int]) -> bool:
    """Whether ``url`` reaches one of maxd's own listeners on this network."""
    try:
        split = urlsplit(url)
        port = split.port or _DEFAULT_PORTS.get(split.scheme)
    except ValueError:
        return False
    return port in engine_ports and is_local_url(url)


def served_locally(url: str, served_from: str | None) -> bool:
    """Whether a page at ``url``, served from ``served_from``, is on the owner's network.

    A web page whose server address Max never saw counts as local: a tab a
    page opened by itself commits its first document before Max can listen
    to it, and a public name may resolve to a router (review-523-r1).
    """
    if is_local_url(url):
        return True
    if served_from is None:
        try:
            return urlsplit(url).scheme in _DEFAULT_PORTS
        except ValueError:
            return True
    return is_local_address(served_from)
