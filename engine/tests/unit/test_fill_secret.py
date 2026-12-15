"""Unit tests for the pure checks behind vault_fill (second review).

These pin the checks the isolated-world fill relies on, so a
mutation that removes one of them fails a test that runs
everywhere — not only in the browser integration suite.
"""

import asyncio
from typing import cast

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from maxd.browser.driver import fill_secret as fill_secret_module
from maxd.browser.driver.fill_secret_logic import origin_refusal, result_from
from maxd.browser.driver.isolated import frame_id_for_url
from maxd.json_types import JsonObject


def testorigin_refusal_accepts_a_secure_named_host() -> None:
    assert origin_refusal("https://bank.example/", "bank.example") is None
    assert origin_refusal("https://bank.example:443/", "bank.example") is None
    assert origin_refusal("https://bank.example/login#signin", "bank.example") is None


def testorigin_refusal_rejects_plain_http() -> None:
    assert origin_refusal("http://bank.example/", "bank.example") == "not_https"


def testorigin_refusal_folds_the_page_host_like_a_browser() -> None:
    """review-553 finding 1: the fill gate compared the page's IDNA 2003
    host with the saved entry's host, so a browser-folded spelling of the
    same site was refused as another site."""
    assert origin_refusal("https://127.0.0.1\u3164/", "127.0.0.1") is None
    assert (
        origin_refusal(
            "https://foo.\U0001f13b\U0001f13e\U0001f132\U0001f130\U0001f13b/", "foo.local"
        )
        is None
    )
    assert (
        origin_refusal(
            "https://\U0001d7cf\U0001d7ce\U0001d7d1.\U0001d7ce.\U0001d7ce.\U0001d7cf/", "103.0.0.1"
        )
        is None
    )


def testorigin_refusal_keeps_sharp_s_and_ss_apart() -> None:
    """A browser opens straße.de as its own IDN, not as strasse.de."""
    assert origin_refusal("https://straße.de/", "strasse.de") == "host_mismatch"
    assert origin_refusal("https://straße.de/", "xn--strae-oqa.de") is None


def testorigin_refusal_rejects_a_lookalike_host() -> None:
    assert origin_refusal("https://bank.example.evil.test/", "bank.example") == "host_mismatch"
    assert origin_refusal("https://evil-bank.example/", "bank.example") == "host_mismatch"


def testorigin_refusal_rejects_a_non_default_port() -> None:
    assert origin_refusal("https://bank.example:8443/", "bank.example") == "bad_port"


def testorigin_refusal_rejects_non_http_urls() -> None:
    assert origin_refusal("about:blank", "bank.example") == "bad_frame"
    assert origin_refusal("data:text/html,<input>", "bank.example") == "bad_frame"
    assert origin_refusal("chrome://extensions", "bank.example") == "not_https"


def testorigin_refusal_rejects_an_invalid_port() -> None:
    assert origin_refusal("https://bank.example:bad/", "bank.example") == "bad_port"


def test_result_from_maps_every_code() -> None:
    # Every code the fill can produce has a refusal sentence.
    for code in ("cross_origin_frame", "fill_failed", "host_mismatch", "run_ended"):
        result = result_from({"ok": False, "code": code})
        assert result.ok is False
        assert result.code == code
    assert result_from({"ok": False, "code": "not_https"}).ok is False
    assert result_from({"ok": True, "length": 5}).ok is True
    assert result_from({"ok": True, "length": 5}).length == 5
    assert result_from("cross_origin_frame").code == "fill_failed"
    assert result_from({"ok": False, "code": "unknown"}).code == "fill_failed"


def test_frame_id_for_url_matches_on_url_and_fragment() -> None:
    tree: JsonObject = {
        "frame": {
            "id": "root",
            "url": "https://bank.example/login",
            "urlFragment": "#signin",
        },
        "childFrames": [],
    }
    assert frame_id_for_url(tree, "https://bank.example/login#signin") == "root"
    assert frame_id_for_url(tree, "https://bank.example/login") is None


def test_frame_id_for_url_returns_none_on_an_ambiguous_match() -> None:
    tree: JsonObject = {
        "frame": {"id": "root", "url": "https://bank.example/"},
        "childFrames": [
            {"frame": {"id": "one", "url": "https://bank.example/frame"}},
            {"frame": {"id": "two", "url": "https://bank.example/frame"}},
        ],
    }
    assert frame_id_for_url(tree, "https://bank.example/frame") is None
    assert frame_id_for_url(tree, "https://bank.example/") == "root"


class _DetachFails:
    async def detach(self) -> None:
        raise PlaywrightError("detach failed")


class _FakeContext:
    async def new_cdp_session(self, page: object) -> _DetachFails:
        return _DetachFails()


class _FakePage:
    context = _FakeContext()


def _stub_isolated(monkeypatch: pytest.MonkeyPatch, calls: list[str]) -> None:
    async def mark(locator: object, marker: str, timeout_ms: int) -> dict[str, object]:
        return {
            "tag": "input",
            "type": "password",
            "autocomplete": "",
            "x": 0,
            "y": 0,
            "width": 10,
            "height": 10,
        }

    async def frame_url(locator: object, timeout_ms: int) -> str:
        return "https://bank.example/login"

    async def unmark(locator: object, timeout_ms: int) -> None:
        calls.append("unmark")

    async def create(cdp: object, url: str) -> int:
        calls.append("create")
        return 7

    async def call(cdp: object, context_id: int, script: str, args: object) -> object:
        calls.append("call")
        return {"ok": True, "length": 6}

    monkeypatch.setattr(fill_secret_module, "_mark_element", mark)
    monkeypatch.setattr(fill_secret_module, "_element_frame_url", frame_url)
    monkeypatch.setattr(fill_secret_module, "_unmark", unmark)
    monkeypatch.setattr(fill_secret_module, "create_isolated_world", create)
    monkeypatch.setattr(fill_secret_module, "call_in_isolated_world", call)


def test_a_detach_failure_does_not_unfill_a_fill_that_worked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """detach raising after a fill that worked returned fill_failed,
    wrote no vault_fill event and could make the model fill twice
    (third review, item 6)."""
    calls: list[str] = []
    _stub_isolated(monkeypatch, calls)

    async def run() -> None:
        result = await fill_secret_module._fill_isolated(  # pyright: ignore[reportPrivateUsage]
            cast(Page, _FakePage()),
            cast(Locator, object()),
            "secret",
            "https://bank.example/login",
            1000,
            lambda: None,
        )
        assert result.ok
        assert result.length == 6
        assert calls == ["create", "call", "unmark"]

    asyncio.run(run())


def test_the_last_check_runs_after_the_world_and_before_the_send(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A Stop landing while the field resolves refuses at the last
    check, after createIsolatedWorld and before the secret is sent
    (third review, item 3)."""
    calls: list[str] = []
    _stub_isolated(monkeypatch, calls)

    def check() -> str:
        calls.append("check")
        return "run_ended"

    async def run() -> None:
        result = await fill_secret_module._fill_isolated(  # pyright: ignore[reportPrivateUsage]
            cast(Page, _FakePage()),
            cast(Locator, object()),
            "secret",
            "https://bank.example/login",
            1000,
            check,
        )
        assert not result.ok
        assert result.code == "run_ended"
        assert calls == ["create", "check", "unmark"]

    asyncio.run(run())
