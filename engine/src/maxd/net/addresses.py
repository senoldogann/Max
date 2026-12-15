"""Which addresses a web tool may reach: the public internet, and nothing else.

Pure functions, no lookup and no request. Every rule about an address is a
decision about text, so this module is built once and read by every fetch
(the plain one in :mod:`maxd.net.fetch`, and the card-image and preview
fetches of task 273).

An address is judged after its spelling is undone: ``::ffff:127.0.0.1``,
``::127.0.0.1`` and ``64:ff9b::127.0.0.1`` carry an IPv4 address, and that
address decides, so a mapped spelling of a loopback address cannot pass as
a public IPv6 one. Loopback, RFC 1918, link-local (cloud metadata lives
there), shared carrier-grade NAT, unique-local IPv6, site-local IPv6,
multicast, reserved and the unspecified address are all refused.

Site-local IPv6 (``fec0::/10``) is refused by its own rule: Python calls
it global, though RFC 3879 deprecated the range and it stays on the local
network.
"""

import ipaddress

import idna

#: Names that are local by their ending, whatever they resolve to.
_LOCAL_SUFFIXES: tuple[str, ...] = (".local", ".internal", ".home.arpa", ".localhost")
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
    if isinstance(address, ipaddress.IPv6Address) and address.is_site_local:
        return "is a site-local address, which stays on the local network"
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
        if parsed.is_site_local:
            return _reason(parsed)
        carried: ipaddress.IPv4Address | None = _carried_ipv4(parsed)
        if carried is not None:
            return None if carried.is_global and not carried.is_multicast else _reason(carried)
    return None if parsed.is_global and not parsed.is_multicast else _reason(parsed)


def is_public_address(text: str) -> bool:
    """Whether ``text`` is a globally routable unicast address."""
    return public_address_problem(text) is None


def ascii_host(host: str) -> str:
    """``host`` in the ASCII (punycode) form web_fetch resolves.

    This is Python's IDNA 2003 fold with Unicode 3.2 tables: fullwidth letters
    and digits, circled digits and the ideographic full stop fold, so a
    fullwidth spelling of ``127.0.0.1`` is ``127.0.0.1`` here. A browser folds
    with UTS 46 and current tables, which reads some hosts differently; see
    :func:`ascii_hosts`. Raises :class:`UnicodeError` when ``host`` has no
    ASCII form (an empty or overlong label); a caller treats that as no valid
    address.
    """
    return host.encode("idna").decode("ascii")


def browser_host(host: str) -> str:
    """``host`` in the ASCII form a browser opens: UTS #46, then IDNA 2008.

    A browser folds a non-ASCII host with UTS 46 and current Unicode tables:
    it drops fillers and variation selectors and maps segmented digits or
    squared letters to ASCII where IDNA 2003 punycodes them, so
    ``127.0.0.1`` followed by a Hangul filler opens 127.0.0.1 in a browser
    (review-553 finding 1). IDNA 2008 keeps ``ß`` distinct from ``ss``, as a
    browser does. A symbol label IDNA 2008 rejects (emoji) and a label the
    codec rejects but a browser's URL parser accepts (a 64-character label)
    keep the IDNA 2003 or UTS 46 spelling, so a fill and a screenshot compare
    the same site. Every rule that matches a host against a browser's site
    uses this fold. Raises :class:`UnicodeError` when ``host`` is empty or UTS
    46 cannot read it; a caller treats that as no valid site.
    """
    name = host.strip().rstrip(".").lower()
    if not name:
        raise UnicodeError("empty host")
    try:
        ipaddress.ip_address(name.strip("[]"))
    except ValueError:
        pass
    else:
        return name.strip("[]")
    remapped = idna.uts46_remap(name, std3_rules=False, transitional=False)
    try:
        return idna.encode(remapped, uts46=False, std3_rules=False).decode("ascii")
    except (UnicodeError, ValueError):
        try:
            return ascii_host(remapped)
        except (UnicodeError, ValueError):
            return remapped.lower()


def readable_host(host: str) -> str:
    """The host as the owner should read it, folded like a browser.

    A host already written in UTS 46 form keeps that readable form, so a
    public IDN such as ``münchen.de`` stays ``münchen.de``. A host that UTS 46
    changes (a filler, a squared letter, a segmented digit) is shown as the
    ASCII name the browser opens, so a card cannot name a different site from
    the one the browser reaches. Raises :class:`UnicodeError` like
    :func:`browser_host`.
    """
    name = host.strip().rstrip(".").lower()
    if not name:
        raise UnicodeError("empty host")
    if name.isascii():
        if "xn--" not in name:
            return name
        try:
            return idna.decode(name)
        except (UnicodeError, ValueError):
            return name
    folded = browser_host(name)
    remapped = idna.uts46_remap(name, std3_rules=False, transitional=False)
    if remapped.casefold() != name.casefold():
        return folded
    try:
        decoded = idna.decode(folded)
    except (UnicodeError, ValueError):
        return name
    return name if decoded.casefold() == name.casefold() else folded


def ascii_hosts(host: str) -> frozenset[str]:
    """Every ASCII name ``host`` may be read as: web_fetch's fold and a browser's.

    A browser folds a non-ASCII host with UTS 46 and current Unicode tables:
    it drops fillers and variation selectors and maps segmented digits or
    squared letters to ASCII where IDNA 2003 punycodes them, so
    ``127.0.0.1`` followed by a Hangul filler opens 127.0.0.1 in a browser
    (review-553 finding 1). A check with no lookup judges both names. Raises
    :class:`UnicodeError` (``idna.IDNAError`` is one) when either fold fails.
    """
    names = {ascii_host(host)}
    if not host.isascii():
        names.add(browser_host(host))
    return frozenset(names)


def host_name_problem(host: str) -> str | None:
    """Why a host may not be reached, by rule, without a lookup.

    A local name is refused by what it is called: ``localhost``, a name under
    ``.local``, ``.internal``, ``.home.arpa`` or ``.localhost``, and a
    single-label name, which is resolved through the local search domains.
    A name with a zone id or a trailing dot is refused too: both are ways to
    write an address that the lookup would read differently. A host that is
    an address answers ``None``; :func:`host_problem` judges it.
    """
    name: str = host.strip().lower()
    if not name:
        return "names no host"
    if "%" in name:
        return "carries a zone id"
    if _is_literal(name):
        return None
    name = name.strip("[]")
    if name.endswith("."):
        return "ends with a dot"
    if name == "localhost":
        return "names this Mac"
    if name.endswith(_LOCAL_SUFFIXES):
        return "is a local name"
    if _looks_numeric(name):
        return "is written as an address but is not one"
    if "." not in name:
        return "is a single-label name"
    return None


def _is_literal(name: str) -> bool:
    """Whether ``name`` is an IPv4 or IPv6 address as written."""
    try:
        ipaddress.ip_address(name.strip("[]"))
    except ValueError:
        return False
    return True


def _looks_numeric(name: str) -> bool:
    """Whether ``name`` is written as the lookup reads an address: ``0177.0.0.1``, ``127.0x1``.

    ``inet_aton`` accepts one to four labels, each decimal, octal (a leading
    zero) or hexadecimal (``0x``). A name it would read as an address is
    refused here as one that was written to be read that way; a name such as
    ``0xide.com`` has a label that is not a number, so it stays a name.
    """
    labels: list[str] = name.split(".")
    if not 1 <= len(labels) <= 4:
        return False
    return all(_numeric_label(label) for label in labels)


def _numeric_label(label: str) -> bool:
    """Whether one address label is decimal, octal or hexadecimal, and not empty.

    A bare ``0x`` is the number 0 to a browser's IPv4 parser, so it counts as
    one (review-553 finding 2).
    """
    if label.startswith(("0x", "0X")):
        return all(character in "0123456789abcdefABCDEF" for character in label[2:])
    if label.startswith("0") and len(label) > 1:
        return _is_digits(label[1:], "01234567")
    return _is_digits(label, "0123456789")


def _is_digits(text: str, allowed: str) -> bool:
    """Whether ``text`` is not empty and holds only characters from ``allowed``."""
    return bool(text) and all(character in allowed for character in text)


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
