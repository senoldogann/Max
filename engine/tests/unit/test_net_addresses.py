"""Unit tests for the address rules behind the web fetch (task 325)."""

import pytest

from maxd.net.addresses import (
    host_name_problem,
    host_problem,
    is_public_address,
    public_address_problem,
)

#: Addresses a public fetch must never reach, and the reason it may not.
REFUSED = (
    "127.0.0.1",
    "127.1.2.3",
    "10.0.0.1",
    "172.16.5.4",
    "172.31.255.255",
    "192.168.1.1",
    "169.254.169.254",  # cloud metadata
    "100.64.0.1",  # shared carrier-grade NAT, a tailnet
    "100.127.255.254",
    "0.0.0.0",
    "224.0.0.1",
    "::1",
    "::",
    "fe80::1",
    "fd12:3456::1",
    "fec0::1",  # site-local, deprecated, still local; Python calls it global
    "fec0:0:0:ffff::1",
    "ff02::1",
    # The same addresses written as IPv6: the IPv4 part decides.
    "::ffff:127.0.0.1",
    "::127.0.0.1",
    "64:ff9b::127.0.0.1",
    "::ffff:169.254.169.254",
    "::ffff:10.1.2.3",
)
PUBLIC = (
    "8.8.8.8",
    "1.1.1.1",
    "93.184.216.34",
    "2606:4700:4700::1111",
    "2001:4860:4860::8888",
    "::ffff:8.8.8.8",
    "64:ff9b::8.8.8.8",
)


@pytest.mark.parametrize("address", REFUSED)
def test_a_private_or_local_address_is_refused_with_a_reason(address: str) -> None:
    assert not is_public_address(address)
    assert public_address_problem(address) is not None


@pytest.mark.parametrize("address", PUBLIC)
def test_a_public_address_is_allowed(address: str) -> None:
    assert public_address_problem(address) is None
    assert is_public_address(address)


def test_the_refusal_names_the_kind_of_address() -> None:
    assert "loopback" in str(public_address_problem("127.0.0.1"))
    assert "carrier-grade" in str(public_address_problem("100.64.0.1"))
    assert "private" in str(public_address_problem("192.168.0.1"))
    assert "link-local" in str(public_address_problem("169.254.1.1"))


def test_text_that_is_not_an_address_is_not_public() -> None:
    assert public_address_problem("example.com") == "is not an IP address"
    assert not is_public_address("")


def test_a_host_that_is_an_address_is_judged_without_a_lookup() -> None:
    assert host_problem("127.0.0.1") is not None
    assert host_problem("[::1]") is not None
    assert host_problem("8.8.8.8") is None


def test_a_host_name_is_left_to_the_resolver() -> None:
    assert host_problem("example.com") is None
    assert host_problem("localhost") is None


#: Hosts refused by their name, before any lookup.
REFUSED_NAMES = (
    "localhost",
    "LOCALHOST",
    "printer",  # single label, resolved through the local search domains
    "mac.local",
    "gateway.internal",
    "box.home.arpa",
    "app.localhost",
    "fe80::1%en0",  # zone id
    "example.com.",  # trailing dot
    "2130706433",  # 127.0.0.1 in one number
    "0177.0.0.1",  # octal spelling
    "127.1",  # short spelling
    "127.0x1",  # hexadecimal inside a dotted spelling
    "0x7f000001",  # hexadecimal spelling
    "127.0x.0.1",  # an empty hex label is 0 to a browser (review-553 finding 2)
    "0x.0x.0x.0x",  # 0.0.0.0 to a browser (review-553 finding 2)
)


@pytest.mark.parametrize("host", REFUSED_NAMES)
def test_a_local_or_odd_name_is_refused_without_a_lookup(host: str) -> None:
    assert host_name_problem(host) is not None


@pytest.mark.parametrize(
    "host",
    (
        "example.com",
        "sub.example.co.uk",
        "0xide.com",
        "0x.example.com",
        "8.8.8.8",
        "[2606:4700::1111]",
        "1.2.3.4.5",
    ),
)
def test_an_ordinary_name_is_left_to_the_resolver(host: str) -> None:
    assert host_name_problem(host) is None


def test_the_name_refusal_names_the_kind_of_name() -> None:
    assert host_name_problem("localhost") == "names this Mac"
    assert host_name_problem("mac.local") == "is a local name"
    assert host_name_problem("printer") == "is a single-label name"
    assert host_name_problem("fe80::1%en0") == "carries a zone id"
    assert host_name_problem("example.com.") == "ends with a dot"
    assert host_name_problem("0x7f000001") == "is written as an address but is not one"


def test_a_site_local_ipv6_address_is_refused() -> None:
    """``fec0::/10`` is site-local, though Python reports it as global (round 4)."""
    assert not is_public_address("fec0::1")
    assert public_address_problem("fec0::1") == (
        "is a site-local address, which stays on the local network"
    )


def test_the_tailnet_range_is_private() -> None:
    assert not is_public_address("fd7a:115c:a1e0::1")
    assert "private" in str(public_address_problem("fd7a:115c:a1e0::1"))
