"""Unit tests: a tab's server address follows the documents it commits (review 523 r2)."""

from maxd.browser.driver.served import ServedAddresses

_TAB = "tab"
_MAIN = "main"
_ROUTER = "https://router.example/secret"
_PUBLIC = "https://pub.example/page"


def _served(url: str, address: str) -> ServedAddresses[str, str]:
    """A tab that loaded ``url`` from ``address``: response, then both commit reports."""
    served: ServedAddresses[str, str] = ServedAddresses()
    served.responded(_TAB, url, address)
    served.moved(_TAB, url)
    served.committed(_TAB, _MAIN, url)
    return served


def test_a_committed_document_has_its_responses_address() -> None:
    assert _served(_ROUTER, "192.168.1.1").lookup(_TAB) == "192.168.1.1"


def test_a_response_that_never_commits_keeps_the_old_address() -> None:
    """found in review 523 r2: a 204 or a download response replaced the address of the
    page the tab still showed, so the router's page read as public."""
    served = _served(_ROUTER, "192.168.1.1")
    served.responded(_TAB, "https://pub.example/204", "93.184.216.34")
    assert served.lookup(_TAB) == "192.168.1.1"


def test_a_new_document_without_its_response_is_unknown() -> None:
    """found in review 523 r2: a back/forward cache restore commits a document with no
    response; the previous page's address must not stay."""
    served = _served(_PUBLIC, "93.184.216.34")
    served.responded(_TAB, "https://pub.example/204", "93.184.216.34")
    served.moved(_TAB, _ROUTER)
    served.committed(_TAB, _MAIN, _ROUTER)
    assert served.lookup(_TAB) is None


def test_a_pending_response_is_dropped_by_another_commit() -> None:
    """found in review 523 r2: a response that did not commit must not be promoted by a
    later commit of its URL that brought no response of its own."""
    served = _served(_ROUTER, "192.168.1.1")
    served.responded(_TAB, _PUBLIC, "93.184.216.34")
    served.committed(_TAB, _MAIN, "https://router.example/other")
    served.committed(_TAB, _MAIN, _PUBLIC)
    assert served.lookup(_TAB) is None


def test_the_address_is_unknown_between_playwrights_move_and_chromes_commit() -> None:
    """found in review 523 r2: Playwright updates ``page.url`` before the tab's DevTools
    session says a new document committed; the old page's address must not pair with it."""
    served = _served(_PUBLIC, "93.184.216.34")
    served.responded(_TAB, _ROUTER, "192.168.1.1")
    served.moved(_TAB, _ROUTER)
    assert served.lookup(_TAB) is None
    served.committed(_TAB, _MAIN, _ROUTER)
    assert served.lookup(_TAB) == "192.168.1.1"


def test_a_reload_of_the_same_address_is_unknown_until_it_commits() -> None:
    """found in review 523 r2: a name may resolve elsewhere on reload, so the same URL
    with a response waiting is not the same document yet."""
    served = _served(_PUBLIC, "93.184.216.34")
    served.responded(_TAB, _PUBLIC, "192.168.1.1")
    served.moved(_TAB, _PUBLIC)
    assert served.lookup(_TAB) is None
    served.committed(_TAB, _MAIN, _PUBLIC)
    assert served.lookup(_TAB) == "192.168.1.1"


def test_a_move_within_the_document_keeps_the_address() -> None:
    served = _served(_PUBLIC, "93.184.216.34")
    served.moved(_TAB, "https://pub.example/app/inbox")
    assert served.lookup(_TAB) is None
    served.within(_TAB, _MAIN, "https://pub.example/app/inbox")
    assert served.lookup(_TAB) == "93.184.216.34"
    # Playwright may report the same move after Chrome did; it is no new document.
    served.moved(_TAB, "https://pub.example/app/inbox#top")
    assert served.lookup(_TAB) == "93.184.216.34"


def test_a_child_frames_move_within_its_document_settles_nothing() -> None:
    served = _served(_PUBLIC, "93.184.216.34")
    served.moved(_TAB, "https://pub.example/elsewhere")
    served.within(_TAB, "child", "https://pub.example/elsewhere")
    assert served.lookup(_TAB) is None


def test_fragments_do_not_hide_a_match_and_forget_clears_the_tab() -> None:
    served = _served(f"{_ROUTER}#top", "192.168.1.1")
    assert served.lookup(_TAB) == "192.168.1.1"
    served.forget(_TAB)
    assert served.lookup(_TAB) is None


def test_pending_responses_are_bounded() -> None:
    served: ServedAddresses[str, str] = ServedAddresses()
    for number in range(100):
        served.responded(_TAB, f"https://pub.example/{number}", "93.184.216.34")
    served.responded(_TAB, _ROUTER, "192.168.1.1")
    served.committed(_TAB, _MAIN, "https://pub.example/0")
    assert served.lookup(_TAB) is None


def test_only_a_move_that_may_still_get_an_address_is_waited_for() -> None:
    """found in review 523 r2: a reader woken by Playwright's move must wait for Chrome's
    commit, but a tab with nothing to give (no document, no response) is not waited on."""
    served = _served(_PUBLIC, "93.184.216.34")
    served.moved(_TAB, _ROUTER)
    assert served.settling(_TAB)
    served.committed(_TAB, _MAIN, _ROUTER)
    assert not served.settling(_TAB)
    empty: ServedAddresses[str, str] = ServedAddresses()
    empty.moved(_TAB, _PUBLIC)
    assert not empty.settling(_TAB) and empty.lookup(_TAB) is None
