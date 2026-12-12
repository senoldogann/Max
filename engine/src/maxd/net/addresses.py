"""Which addresses a web tool may reach: the public internet, and nothing else.

Pure functions, no lookup and no request. Every rule about an address is a
decision about text, so this module is built once and read by every fetch
(the plain one in :mod:`maxd.net.fetch`, and the card-image and preview
fetches of task 273).

An address is judged after its spelling is undone: ``::ffff:127.0.0.1``,
``::127.0.0.1`` and ``64:ff9b::127.0.0.1`` carry an IPv4 address, and that
address decides, so a mapped spelling of a loopback address cannot pass as
a public IPv6 one. Loopback, RFC 1918, link-local (cloud metadata lives
there), shared carrier-grade NAT, unique-local IPv6, multicast, reserved
and the unspecified address are all refused.
"""

import ipaddress

_NAT64: ipaddress.IPv6Network = ipaddress.IPv6Network("64:ff9b::/96")
_IPV4_COMPATIBLE: ipaddress.IPv6Network = ipaddress.IPv6Network("::/96")
_CGNAT: ipaddress.IPv4Network = ipaddress.IPv4Network("100.64.0.0/10")


def _carried_ipv4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address ``address`` carries (mapped, compatible or through NAT64), or ``None``."""
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address in _NAT64 or address in _IPV4_COMPATIBLE:
        return ipaddress.IPv4Address(int(address) & 0xFFFF_FFFF)
    return None


def _reason(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    """Why a public fetch may not reach ``address``, in words the owner reads."""
    if address.is_loopback:
        return "is a loopback address, which names this Mac"
    if isinstance(address, ipaddress.IPv4Address) and address in _CGNAT:
        return "is a shared carrier-grade NAT address, such as a tailnet"
    if address.is_link_local:
        return "is a link-local address, which stays on the local network"
    if address.is_private:
        return "is a private network address"
    if address.is_multicast:
        return "is a multicast address"
    if address.is_unspecified:
        return "names no host"
    return "is not a globally reachable address"


def public_address_problem(text: str) -> str | None:
    """Why ``text`` may not be reached by a public fetch, or ``None`` when it is public.

    Text that is not an address at all is a problem too: a caller that asks
    this has an address in hand, and what it cannot read is not known to be
    public.
    """
    try:
        parsed: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(
            text.strip("[]")
        )
    except ValueError:
        return "is not an IP address"
    if isinstance(parsed, ipaddress.IPv6Address):
        carried: ipaddress.IPv4Address | None = _carried_ipv4(parsed)
        if carried is not None:
            return None if carried.is_global and not carried.is_multicast else _reason(carried)
    return None if parsed.is_global and not parsed.is_multicast else _reason(parsed)


def is_public_address(text: str) -> bool:
    """Whether ``text`` is a globally routable unicast address."""
    return public_address_problem(text) is None


def host_problem(host: str) -> str | None:
    """Why a host that is an address may not be reached, without a lookup.

    A host name answers ``None``: whether it is public is known only after
    it is resolved, which is the fetch's job. ``host`` is a URL host, so an
    IPv6 address may still carry its brackets.
    """
    literal: str = host.strip("[]")
    try:
        ipaddress.ip_address(literal)
    except ValueError:
        return None
    return public_address_problem(literal)
