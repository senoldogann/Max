"""Unit tests for the pure checks behind vault_fill (second review).

These pin the checks the isolated-world fill relies on, so a
mutation that removes one of them fails a test that runs
everywhere — not only in the browser integration suite.
"""

from maxd.browser.driver.fill_secret import _origin_refusal, _result_from  # pyright: ignore[reportPrivateUsage]
from maxd.browser.driver.isolated import frame_id_for_url
from maxd.json_types import JsonObject


def test_origin_refusal_accepts_a_secure_named_host() -> None:
    assert _origin_refusal("https://bank.example/", "bank.example") is None
    assert _origin_refusal("https://bank.example:443/", "bank.example") is None
    assert _origin_refusal("https://bank.example/login#signin", "bank.example") is None


def test_origin_refusal_rejects_plain_http() -> None:
    assert _origin_refusal("http://bank.example/", "bank.example") == "not_https"


def test_origin_refusal_rejects_a_lookalike_host() -> None:
    assert _origin_refusal("https://bank.example.evil.test/", "bank.example") == "host_mismatch"
    assert _origin_refusal("https://evil-bank.example/", "bank.example") == "host_mismatch"


def test_origin_refusal_rejects_a_non_default_port() -> None:
    assert _origin_refusal("https://bank.example:8443/", "bank.example") == "bad_port"


def test_origin_refusal_rejects_non_http_urls() -> None:
    assert _origin_refusal("about:blank", "bank.example") == "bad_frame"
    assert _origin_refusal("data:text/html,<input>", "bank.example") == "bad_frame"
    assert _origin_refusal("chrome://extensions", "bank.example") == "not_https"


def test_origin_refusal_rejects_an_invalid_port() -> None:
    assert _origin_refusal("https://bank.example:bad/", "bank.example") == "bad_port"


def test_result_from_maps_every_code() -> None:
    # Every code the fill can produce has a refusal sentence.
    for code in ("cross_origin_frame", "fill_failed", "host_mismatch", "run_ended"):
        result = _result_from({"ok": False, "code": code})
        assert result.ok is False
        assert result.code == code
    assert _result_from({"ok": False, "code": "not_https"}).ok is False
    assert _result_from({"ok": True, "length": 5}).ok is True
    assert _result_from({"ok": True, "length": 5}).length == 5
    assert _result_from("cross_origin_frame").code == "fill_failed"
    assert _result_from({"ok": False, "code": "unknown"}).code == "fill_failed"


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
