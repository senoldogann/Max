"""Unit tests: local-network pages are System settings, maxd's own ports never open (task 203)."""

import pytest

from maxd.agent.gate.classifier import GateTarget, RiskCategory, classify
from maxd.local_network import is_engine_url, is_local_address, is_local_url, served_locally

LOCAL_URLS = (
    "http://127.0.0.1/",
    "http://127.0.0.1.:8080/",
    "http://localhost:3000/",
    "http://LOCALHOST./",
    "http://app.localhost/",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
    "http://[fe80::1%25en0]/",
    "http://[fd12:3456::1]/",
    "http://10.0.0.1/",
    "http://172.16.5.4/",
    "http://192.168.1.1/admin",
    "https://169.254.169.254/latest/meta-data/",
    "http://100.101.102.103/",  # a tailnet (shared CGNAT) address
    "http://0.0.0.0:8080/",
    "http://router/",
    "http://printer.local/",
    "http://nas.lan/",
    "http://fritz.home.arpa/",
    # Spellings Chrome canonicalizes to a loopback or private address.
    "http://2130706433/",
    "http://0x7f.1/",
    "http://0177.0.0.1/",
    "http://127.1/",
    "http://192.168.0x1.1/",
    "http://127.0.0.%31/",
    "http://" + "127.0.0.1".translate({ord(d): 0xFF10 + int(d) for d in "0123456789"}) + "/",
    "http://127。0。0。1/",
    # A browser folds these to a loopback or metadata address; the site
    # gate must see the same site (review-553 finding 1).
    "http://127.0.0.1\u3164/",
    "http://169.254.169.254\uffa0/",
    "http://127.0.0.1\U000e0100/",
)
PUBLIC_URLS = (
    "https://example.com/",
    "https://8.8.8.8/",
    "https://[2606:4700:4700::1111]/",
    "https://172.32.0.1/",
    "https://192.169.1.1/",
    "https://localhost.example.com/",
    "https://1.2.3.4.example.net/",
    "about:blank",
)


@pytest.mark.parametrize("url", LOCAL_URLS)
def test_local_hosts_in_every_spelling_are_local(url: str) -> None:
    assert is_local_url(url)


@pytest.mark.parametrize("url", PUBLIC_URLS)
def test_public_hosts_are_not_local(url: str) -> None:
    assert not is_local_url(url)


def test_served_addresses_are_judged_like_hosts() -> None:
    assert is_local_address("192.168.1.1")
    assert is_local_address("::1")
    assert is_local_address("[::ffff:10.0.0.1]")
    assert not is_local_address("93.184.216.34")
    assert not is_local_address("not an address")


def test_engine_urls_are_maxd_ports_on_a_local_host() -> None:
    ports = frozenset({8770, 8771})
    assert is_engine_url("http://127.0.0.1:8770/v1/health", ports)
    assert is_engine_url("http://[::1]:8771/", ports)
    assert is_engine_url("http://100.64.0.7:8771/v1/live", ports)
    assert not is_engine_url("http://127.0.0.1:8080/", ports)
    assert not is_engine_url("https://example.com:8770/", ports)
    assert not is_engine_url("http://127.0.0.1/", frozenset())


@pytest.mark.parametrize("tool", ["browser_navigate", "browser_look", "browser_find"])
def test_opening_or_reading_a_local_page_is_system_settings(tool: str) -> None:
    action = "navigate" if tool == "browser_navigate" else "look"
    verdict = classify(GateTarget(tool, action, url="http://192.168.1.1/"))
    assert verdict.risky
    assert verdict.category is RiskCategory.SYSTEM_SETTINGS
    public = classify(GateTarget(tool, action, url="https://example.com/"))
    assert public.category is RiskCategory.NONE
    served = classify(
        GateTarget(tool, action, url="http://192.168.1.1.nip.io/", local_network=True)
    )
    assert served.category is RiskCategory.SYSTEM_SETTINGS


def test_acting_on_a_local_page_is_judged_by_its_control_only() -> None:
    """The page was already judged when it was read; a step there is not System settings."""
    click = GateTarget(
        "browser_act",
        "click",
        url="http://192.168.1.1/",
        element_role="button",
        element_name="Status",
    )
    assert classify(click).category is RiskCategory.NONE
    desktop = GateTarget("desktop_look", "look", url="http://192.168.1.1/")
    assert classify(desktop).category is RiskCategory.NONE


def test_a_web_page_whose_server_is_unknown_counts_as_local() -> None:
    """review-523-r1 HIGH: a tab a page opened commits its first document before Max
    listens, so its server is unknown; it passed as public, though a public name can
    resolve to a router."""
    assert served_locally("https://router.example/", None)
    assert served_locally("http://router.example/", None)
    assert served_locally("https://shop.example/", "10.0.0.1")
    assert not served_locally("https://shop.example/", "93.184.216.34")
    assert served_locally("http://192.168.1.1/", "93.184.216.34")
    # Not a web page: nothing was served, nothing local to protect.
    assert not served_locally("about:blank", None)
    assert not served_locally("data:text/html,hi", None)


NEW_PRIVATE_SUFFIX_URLS = (
    "http://nas.home/",
    "https://wiki.corp/",
    "http://files.intranet/",
    "http://abc2def.onion/",
    "http://deep.sub.nas.home:8080/",
)


@pytest.mark.parametrize("url", NEW_PRIVATE_SUFFIX_URLS)
def test_home_corp_intranet_and_onion_names_are_local(url: str) -> None:
    """Security review of PR #647: a dropped suffix would rule these as public Web."""
    assert is_local_url(url)


@pytest.mark.parametrize("url", NEW_PRIVATE_SUFFIX_URLS)
def test_visiting_a_home_corp_intranet_or_onion_name_is_system_settings(url: str) -> None:
    verdict = classify(GateTarget("browser_navigate", "navigate", url=url))
    assert verdict.risky
    assert verdict.category is RiskCategory.SYSTEM_SETTINGS


@pytest.mark.parametrize(
    "url", ["https://home.example.com/", "https://corp.com/", "https://onion.net/"]
)
def test_names_that_only_contain_those_words_stay_public(url: str) -> None:
    assert not is_local_url(url)
