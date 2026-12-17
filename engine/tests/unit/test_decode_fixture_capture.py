"""Capture tests for live fixture responses and schema-declared baseline gaps."""

import email.message
import io
import json
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path

import pytest

from maxd.browser.teach_service import TeachState

REPO = Path(__file__).parents[3]
sys.path.insert(0, str(REPO / "engine" / "scripts"))
from decode_fixture_attachments import capture_attachments  # noqa: E402
from decode_fixture_card_picture import (  # noqa: E402
    _FIXTURE_PNG,  # pyright: ignore[reportPrivateUsage]
    capture_card_picture,
)
from decode_fixture_routes import (  # noqa: E402
    Capture,
    _capture_attachment,  # pyright: ignore[reportPrivateUsage]
    _capture_browser_profile,  # pyright: ignore[reportPrivateUsage]
    _capture_conversation_change,  # pyright: ignore[reportPrivateUsage]
    _capture_run_resume,  # pyright: ignore[reportPrivateUsage]
    _capture_secret_settings,  # pyright: ignore[reportPrivateUsage]
    capture_browser_teach,
)
from decode_fixture_skills import capture_skills  # noqa: E402
from decode_fixture_table import ROUTES  # noqa: E402
from upgrade_client import ApiError, Client  # noqa: E402


class _Response:
    """The slice of an HTTP response http_status_json reads."""

    def __init__(
        self, status: int, body: bytes, headers: email.message.Message | None = None
    ) -> None:
        self.status = status
        self._body = body
        self.headers = headers if headers is not None else email.message.Message()

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _engine(monkeypatch: pytest.MonkeyPatch, answers: dict[str, tuple[int, bytes]]) -> Client:
    """Answer each request whose path contains a key with that reply."""

    def urlopen(request: urllib.request.Request, timeout: float | None = None) -> _Response:
        for path, (status, body) in answers.items():
            if path in request.full_url:
                if status >= 400:
                    raise urllib.error.HTTPError(
                        request.full_url, status, "error", email.message.Message(), io.BytesIO(body)
                    )
                return _Response(status, body)
        raise AssertionError(f"unexpected request {request.full_url}")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return Client("http://127.0.0.1:8770", "fixture-token", 3, {})


def _entry(capture: Capture, name: str) -> Mapping[str, object]:
    return next(entry for entry in capture.entries if entry["name"] == name)


def test_a_baseline_without_the_change_route_does_not_call_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = _engine(monkeypatch, {})
    capture = Capture(tmp_path, omitted_gets=frozenset({"conversation-change"}))

    _capture_conversation_change(client, capture, "conversation-1")

    assert capture.bodies == {}
    assert capture.entries == []
    assert not (tmp_path / "conversation-change.json").exists()


def test_the_change_route_is_captured_live_where_served(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = _engine(monkeypatch, {"/change": (200, b'{"change_token":"live-token"}')})
    capture = Capture(tmp_path)

    _capture_conversation_change(client, capture, "conversation-1")

    assert capture.bodies["conversation-change"] == {"change_token": "live-token"}
    assert _entry(capture, "conversation-change")["source"] == "live"


def test_a_baseline_without_secret_requests_does_not_call_the_list(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = _engine(
        monkeypatch, {"/v1/settings": (200, b'{"values":{},"sources":{},"file_problem":null}')}
    )
    capture = Capture(tmp_path, omitted_gets=frozenset({"secret-requests"}))

    _capture_secret_settings(client, capture)

    assert "secret-requests" not in capture.bodies
    assert _entry(capture, "settings")["source"] == "live"


@pytest.mark.parametrize("status", [404, 500])
def test_an_advertised_change_route_error_fails_the_capture(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, status: int
) -> None:
    """An error on an advertised GET is not a license to invent a fixture."""
    client = _engine(monkeypatch, {"/change": (status, b'{"detail":"boom"}')})
    capture = Capture(tmp_path)

    with pytest.raises(ApiError, match=str(status)):
        _capture_conversation_change(client, capture, "conversation-1")

    assert capture.entries == []


def test_the_attachment_read_is_captured_as_bytes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 623: MaxKit reads a picture's bytes, so the capture stores
    one picture and records the read as a bytes fixture, not JSON."""
    png = b"\x89PNG\r\n\x1a\nfixture"
    seen: list[str] = []

    def urlopen(request: urllib.request.Request, timeout: float | None = None) -> _Response:
        seen.append(f"{request.get_method()} {request.full_url}")
        assert "/v1/attachments/" in request.full_url
        if request.get_method() == "PUT":
            return _Response(201, b"{}")
        return _Response(200, png)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    client = Client("http://127.0.0.1:8770", "fixture-token", 3, {})
    capture = Capture(tmp_path)

    _capture_attachment(client, capture, "conversation-1")

    assert [line.split(" ")[0] for line in seen] == ["PUT", "GET"]
    entry = _entry(capture, "attachment-read")
    assert entry["kind"] == "bytes"
    assert entry["file"] == "attachment-read.bin"
    assert entry["source"] == "live"
    assert (tmp_path / "attachment-read.bin").read_bytes() == png


def test_the_browser_profile_fixtures_are_synthesised(tmp_path: Path) -> None:
    """Found in the task 555 review (PR #418): the Chrome sign-in
    routes MaxKit calls had no fixture row, and calling them in the
    capture would copy the owner's real Chrome profile and open a
    real window, so their fixtures are built, never called.
    """
    capture = Capture(tmp_path)

    _capture_browser_profile(capture)

    assert capture.bodies["browser-import-chrome"] == {
        "source_profile": "Default",
        "readable_cookies": 7,
        "copied": [{"name": "Cookies", "byte_size": 8192}],
        "staging_left": None,
    }
    assert capture.bodies["browser-sign-in-window"] == {"opened": True}
    for name in ("browser-import-chrome", "browser-sign-in-window"):
        assert _entry(capture, name)["source"] == "synthesised"
        assert json.loads((tmp_path / f"{name}.json").read_text()) == capture.bodies[name]


def test_teach_fixtures_cover_every_response_without_opening_chrome(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 551 / PR #475: MaxKit calls five routes even if the seed cannot teach."""
    client = _engine(monkeypatch, {})
    capture = Capture(tmp_path)
    capture.bodies["version"] = {"features": []}

    capture_browser_teach(client, capture)

    expected = {
        "browser-teach": None,
        "browser-teach-start": "recording",
        "browser-teach-stop": "review",
        "browser-teach-discard": None,
        "browser-teach-save": None,
    }
    assert {str(entry["name"]) for entry in capture.entries} == expected.keys()
    for name, phase in expected.items():
        entry = _entry(capture, name)
        assert entry["source"] == "synthesised"
        fixture = TeachState.model_validate_json((tmp_path / f"{name}.json").read_bytes())
        assert fixture.phase == phase
        assert fixture.review == (("click",) if phase == "review" else ())
        assert fixture.steps == (1 if phase == "review" else 0)
        assert (fixture.lesson_id is not None) == (phase is not None)


def test_advertised_teach_status_is_captured_not_simulated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = _engine(
        monkeypatch, {"/v1/browser-teach": (200, b'{"steps":0,"review":[],"phase":null}')}
    )
    capture = Capture(tmp_path)
    capture.bodies["version"] = {"features": ["browser_teach"]}

    capture_browser_teach(client, capture)

    assert _entry(capture, "browser-teach")["source"] == "live"
    assert capture.bodies["browser-teach"] == {"steps": 0, "review": [], "phase": None}
    assert _entry(capture, "browser-teach-start")["source"] == "synthesised"


def test_an_advertised_teach_status_error_is_not_hidden(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = _engine(monkeypatch, {"/v1/browser-teach": (404, b'{"detail":"Unavailable"}')})
    capture = Capture(tmp_path)
    capture.bodies["version"] = {"features": ["browser_teach"]}

    with pytest.raises(ApiError, match="404"):
        capture_browser_teach(client, capture)

    assert not capture.entries


def test_skills_fixtures_are_live_responses_from_the_inert_pilot(tmp_path: Path) -> None:
    """Task 236 after #357: every client route needs a fixture without enabling production."""
    capture = Capture(tmp_path)

    capture_skills(tmp_path / "engine", capture)

    assert set(capture.bodies) == {row.name for row in ROUTES if row.pilot_only}
    assert all(entry["source"] == "live" for entry in capture.entries)
    assert _entry(capture, "skill-delete")["status"] == 204
    assert _entry(capture, "skill-literal-message")["status"] == 201
    assert _entry(capture, "skill-invocation")["status"] == 201


def test_attachment_fixtures_are_live_upload_and_delete(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 574: MaxKit uploads and deletes attachments, so each
    route's fixture is the live status of one throwaway file. The
    read is main's bytes fixture (task 623), found at the merge."""
    requests: list[urllib.request.Request] = []
    answers = {"PUT": (201, b'{"id":"fixture"}')}

    def urlopen(request: urllib.request.Request, timeout: float | None = None) -> _Response:
        requests.append(request)
        status, body = answers.get(request.get_method(), (204, b""))
        return _Response(status, body)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    client = Client("http://127.0.0.1:8770", "fixture-token", 3, {})
    capture = Capture(tmp_path)
    capture.bodies["version"] = {"features": []}

    capture_attachments(client, capture, "conversation-1")

    assert [request.get_method() for request in requests] == ["PUT", "DELETE"]
    assert len({request.full_url for request in requests}) == 1
    assert "/v1/attachments/" in requests[0].full_url
    assert requests[0].data == b"Fixture attachment.\n"
    assert requests[0].get_header("X-max-conversation-id") == "conversation-1"
    assert requests[0].get_header("X-max-filename") == "fixture.txt"
    expected = {"attachment-upload": 201, "attachment-delete": 204}
    for name, status in expected.items():
        entry = _entry(capture, name)
        assert entry["source"] == "live"
        assert entry["status"] == status
        assert json.loads((tmp_path / f"{name}.json").read_text()) == {"status": status}


def test_the_card_picture_fixture_is_a_live_read_of_a_stored_picture(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 626: no route stores a card picture and the seed cannot
    fetch one, so the capture plants one through the media store and
    the fixture is the live status of reading it back."""
    requests: list[urllib.request.Request] = []
    headers = email.message.Message()
    headers["Content-Type"] = "image/png"
    headers["X-Content-Type-Options"] = "nosniff"

    def urlopen(request: urllib.request.Request, timeout: float | None = None) -> _Response:
        requests.append(request)
        return _Response(200, _FIXTURE_PNG, headers)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    client = Client("http://127.0.0.1:8770", "fixture-token", 3, {})
    capture = Capture(tmp_path)
    capture.bodies["version"] = {"features": ["card_media"]}

    capture_card_picture(client, capture, tmp_path / "data")

    assert [request.get_method() for request in requests] == ["GET"]
    assert "/v1/media/" in requests[0].full_url
    assert requests[0].get_header("Authorization") == "Bearer fixture-token"
    assert requests[0].get_header("X-max-api") == "3"
    stored = list((tmp_path / "data" / "artifacts" / "media").iterdir())
    assert [path.read_bytes() for path in stored] == [_FIXTURE_PNG]
    entry = _entry(capture, "card-picture")
    assert entry["source"] == "live"
    assert entry["status"] == 200
    assert json.loads((tmp_path / "card-picture.json").read_text()) == {"status": 200}


def test_a_baseline_without_card_media_synthesises_the_card_picture(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The baseline tag predates the route, so its fixture is marked
    synthesised and nothing is planted or requested."""

    def urlopen(request: urllib.request.Request, timeout: float | None = None) -> _Response:
        raise AssertionError(f"unexpected request {request.full_url}")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    client = Client("http://127.0.0.1:8770", "fixture-token", 3, {})
    capture = Capture(tmp_path)
    capture.bodies["version"] = {"features": []}

    capture_card_picture(client, capture, tmp_path / "data")

    entry = _entry(capture, "card-picture")
    assert entry["source"] == "synthesised"
    assert entry["status"] == 200
    assert not (tmp_path / "data").exists()


def test_an_advertised_card_picture_error_is_not_hidden(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An engine listing card_media must serve the stored picture;
    a 404 there fails the capture instead of synthesising over it."""
    client = _engine(monkeypatch, {"/v1/media/": (404, b'{"detail":"media not found"}')})
    capture = Capture(tmp_path)
    capture.bodies["version"] = {"features": ["card_media"]}

    with pytest.raises(ApiError, match="404"):
        capture_card_picture(client, capture, tmp_path / "data")

    assert not capture.entries


def test_the_resume_fixture_is_the_send_answer_marked_synthesised(tmp_path: Path) -> None:
    """Task 346: the seed holds no cut-off run, so the resume route's
    fixture is the send answer's ``CreatedRun``, marked synthesised."""
    capture = Capture(tmp_path)
    capture.bodies["message-send"] = {"run_id": "run-1", "run_state": "running"}

    _capture_run_resume(capture)

    entry = _entry(capture, "run-resume")
    assert entry["source"] == "synthesised"
    assert entry["route"] == "POST /v1/runs/{run_id}/resume"
    assert entry["status"] == 201
    written = json.loads((tmp_path / "run-resume.json").read_text())
    assert written == {"run_id": "run-1", "run_state": "running"}
