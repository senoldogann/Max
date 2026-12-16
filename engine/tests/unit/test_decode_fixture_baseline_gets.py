"""Task 675: baseline capture must not call a head-only guarded GET."""

import sys
from pathlib import Path

import pytest

from support.api_compat_baseline import baseline

REPO = Path(__file__).parents[3]
sys.path.insert(0, str(REPO / "engine/scripts"))
import decode_fixture_routes as capture_routes  # noqa: E402
import decode_fixture_synth as synth  # noqa: E402
from decode_fixture_route import Route  # noqa: E402
from decode_fixture_routes import Capture  # noqa: E402
from decode_fixture_schema import omitted_baseline_gets  # noqa: E402
from decode_fixture_table import EnumSlot  # noqa: E402
from upgrade_client import ApiError, Client  # noqa: E402
from upgrade_json import Json, JsonObject, as_object, parse  # noqa: E402

LIBRARY = Route("library", "GET", "/v1/library", "[LibraryItem]", "json")


def test_a_get_missing_from_the_tag_is_not_called_or_synthesised(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    head = as_object(parse((REPO / "engine/openapi.json").read_text()))
    old, _ = baseline("stable-20261215")
    assert LIBRARY.template in as_object(head["paths"])
    missing = omitted_baseline_gets(old, (LIBRARY,))
    assert missing == {LIBRARY.name: LIBRARY.template}
    monkeypatch.setattr(capture_routes, "ROUTES", (LIBRARY,))
    monkeypatch.setattr(synth, "ENUM_SLOTS", (EnumSlot("library", "[].kind", ("file", "media")),))

    def unexpected(
        method: str, url: str, body: JsonObject | None, headers: dict[str, str]
    ) -> tuple[int, Json]:
        raise AssertionError(f"baseline capture contacted {method} {url}")

    monkeypatch.setattr(capture_routes, "http_status_json", unexpected)
    capture = Capture(tmp_path, omitted_gets=frozenset(missing))
    client = Client("http://127.0.0.1:8770", "fixture-token", 3, {})
    capture.call(client, "library", "/v1/library?limit=200", None, {})
    assert not capture.entries
    assert synth.enum_fixtures(
        capture.bodies,
        {"library": LIBRARY.swift_type},
        old,
        tmp_path,
        reference_openapi=head,
        omitted_gets=capture.omitted_gets,
    ) == ([], {})
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("status", [404, 500])
@pytest.mark.parametrize("baseline_mode", [False, True])
def test_head_or_advertised_baseline_get_propagates_http_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, status: int, baseline_mode: bool
) -> None:
    settings = Route("settings", "GET", "/v1/settings", "EngineSettingsOut", "json")
    old, _ = baseline("stable-20261215")
    missing = omitted_baseline_gets(old, (settings,)) if baseline_mode else {}
    assert not missing
    monkeypatch.setattr(capture_routes, "ROUTES", (settings,))

    def fail(
        method: str, url: str, body: JsonObject | None, headers: dict[str, str]
    ) -> tuple[int, Json]:
        assert method == "GET" and url.endswith(settings.template)
        raise ApiError("fixture response failure", status=status)

    monkeypatch.setattr(capture_routes, "http_status_json", fail)
    capture = Capture(tmp_path, omitted_gets=frozenset(missing))
    client = Client("http://127.0.0.1:8770", "fixture-token", 3, {})
    with pytest.raises(ApiError, match="fixture response failure") as error:
        capture.call(client, settings.name, settings.template, None, {})
    assert error.value.status == status
    assert not capture.entries


def test_a_needs_you_404_on_an_engine_with_the_route_is_not_masked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fail(
        method: str, url: str, body: JsonObject | None, headers: dict[str, str]
    ) -> tuple[int, Json]:
        assert method == "GET" and url.endswith("/v1/needs-you")
        raise ApiError("GET /v1/needs-you -> 404: not found", status=404)

    monkeypatch.setattr(capture_routes, "http_status_json", fail)
    capture = Capture(tmp_path)
    client = Client("http://127.0.0.1:8770", "fixture-token", 3, {})
    with pytest.raises(ApiError, match="404") as error:
        capture_routes._capture_needs_you(client, capture)  # pyright: ignore[reportPrivateUsage]
    assert error.value.status == 404
    assert not capture.entries


def test_a_baseline_without_needs_you_does_not_call_or_synthesise_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def unexpected(
        method: str, url: str, body: JsonObject | None, headers: dict[str, str]
    ) -> tuple[int, Json]:
        raise AssertionError(f"baseline capture contacted {method} {url}")

    monkeypatch.setattr(capture_routes, "http_status_json", unexpected)
    capture = Capture(tmp_path, omitted_gets=frozenset({"needs-you"}))
    client = Client("http://127.0.0.1:8770", "fixture-token", 3, {})
    capture_routes._capture_needs_you(client, capture)  # pyright: ignore[reportPrivateUsage]
    assert not capture.entries
    assert "needs-you" not in capture.bodies
