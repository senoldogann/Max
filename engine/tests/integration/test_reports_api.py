"""Device-gated problem reports use the same local-only store on both listeners."""

import asyncio
import base64
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, cast
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import Depends, FastAPI, Response
from fastapi.testclient import TestClient
from starlette.types import ASGIApp

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.auth import require_device
from maxd.api.diagnostic_reports import DiagnosticsListener, select_diagnostic_report
from maxd.api.listeners import Listeners
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.reports import ReportStore
from maxd.store.tokens import Device


def report() -> dict[str, object]:
    return {
        "id": str(uuid4()),
        "created_at": "2026-12-10T20:00:00Z",
        "note": "PRIVATE PROBLEM NOTE",
        "platform": "ios",
        "app_version": "0.1.0",
        "app_build": "17",
        "os_version": "26.0",
        "device_model": "iPhone",
        "api_version": 2,
        "connection": "live",
        "screen": "chat",
        "conversation_id": None,
        "events": [{"kind": "screen", "at": "2026-12-10T20:00:00Z", "screen": "chat"}],
        "previous_session_events": [],
        "screenshot_jpeg": base64.b64encode(b"\xff\xd8\xfftest-jpeg").decode("ascii"),
    }


def service(path: Path) -> tuple[Listeners, Settings, dict[str, str], dict[str, str]]:
    settings = Settings(data_dir=path)
    app = create_app(settings, None)
    tokens = DeviceTokenStore(settings.database_path)
    local = tokens.replace_local_token("local")
    paired = tokens.create_device_token("phone")
    tailnet = cast(ASGIApp, app.state.tailnet_app)
    return (
        Listeners(app, tailnet, settings.tailnet_port),
        settings,
        {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {local}"},
        {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {paired}"},
    )


def test_create_replay_conflict_and_no_read_route_on_both_listeners(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    app, settings, local, paired = service(tmp_path)
    body = report()
    route = f"/v1/reports/{body['id']}"
    request_id = str(uuid4())

    async def scenario() -> tuple[httpx.Response, httpx.Response, httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=app)
        async with (
            httpx.AsyncClient(
                transport=transport, base_url=f"http://127.0.0.1:{settings.port}"
            ) as mac,
            httpx.AsyncClient(
                transport=transport, base_url=f"http://127.0.0.1:{settings.tailnet_port}"
            ) as phone,
        ):
            return (
                await mac.put(route, json=body, headers=local | {"X-Max-Request-Id": request_id}),
                await phone.put(route, json=dict(reversed(list(body.items()))), headers=paired),
                await phone.put(route, json=body | {"note": "other"}, headers=paired),
                await phone.get(route, headers=paired),
            )

    with caplog.at_level(logging.INFO):
        created, replay, conflict, read = asyncio.run(scenario())
    assert (created.status_code, replay.status_code) == (201, 200)
    assert created.json() == replay.json() == {"id": body["id"]}
    assert conflict.status_code == 409 and conflict.content == b""
    assert read.status_code in {404, 405}
    received = [log for log in caplog.records if log.msg == "report_received"]
    assert len(received) == 1
    assert "PRIVATE PROBLEM NOTE" not in repr(received[0].__dict__)
    assert any(log.__dict__.get("request_id") == request_id for log in caplog.records)
    gallery = tmp_path / "reports"
    assert gallery.stat().st_mode & 0o777 == 0o700
    image = gallery / f"{body['id']}.jpg"
    assert image.stat().st_mode & 0o777 == 0o600
    assert image.read_bytes().startswith(b"\xff\xd8\xff")


def test_invalid_reports_do_not_echo_the_payload(tmp_path: Path) -> None:
    app, _, headers, _ = service(tmp_path)
    body = report()
    url = f"/v1/reports/{body['id']}"
    invalid = (
        body | {"platform": "not-a-platform", "secret_extra": "PRIVATE EXTRA"},
        body | {"screenshot_jpeg": "cHJpdmF0ZSBub24tSlBFRw=="},
        body | {"id": str(uuid4())},
        body | {"created_at": "1700000000"},
        body | {"events": [{"kind": "stream", "at": body["created_at"], "event": "unrecognized"}]},
    )
    with cast(httpx.Client, TestClient(app)) as client:
        for bad in invalid:
            out = client.put(url, headers=headers, json=bad)
            assert out.status_code == 422
            assert out.json() == {"detail": "Invalid problem report."}
        out = client.put(url, headers=headers, content=b"{PRIVATE INPUT")
        assert out.status_code == 422
        assert b"PRIVATE" not in out.content


def test_body_limit_is_streamed_and_authentication_precedes_body_read(tmp_path: Path) -> None:
    app, _, headers, _ = service(tmp_path)
    url = f"/v1/reports/{uuid4()}"
    chunks = 0

    async def upload() -> AsyncIterator[bytes]:
        nonlocal chunks
        for _ in range(10):
            chunks += 1
            yield b"x" * (1024 * 1024)

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            unauthorized = await client.put(url, content=upload())
            assert unauthorized.status_code == 401
            assert chunks == 0
            oversized = await client.put(url, headers=headers, content=upload())
            assert oversized.status_code == 413
            assert "content-length" not in oversized.request.headers
            assert chunks == 7

    asyncio.run(scenario())


def test_new_report_rate_limit_does_not_consume_or_reject_replays(tmp_path: Path) -> None:
    app, _, headers, _ = service(tmp_path)
    created = report() | {"screenshot_jpeg": None}
    url = f"/v1/reports/{created['id']}"
    with cast(httpx.Client, TestClient(app)) as client:
        assert client.put(url, headers=headers, json=created).status_code == 201
        for _ in range(8):
            assert client.put(url, headers=headers, json=created).status_code == 200
        for _ in range(29):
            candidate = created | {"id": str(uuid4())}
            assert (
                client.put(
                    f"/v1/reports/{candidate['id']}", headers=headers, json=candidate
                ).status_code
                == 201
            )
        denied = client.put(f"/v1/reports/{uuid4()}", headers=headers, content=b"must not parse")
        assert denied.status_code == 429
        assert client.put(url, headers=headers, json=created).status_code == 200


@pytest.mark.parametrize(
    ("limit", "value"),
    [("MAX_OPEN", 1), ("MAX_SCREENSHOT_TOTAL", 16)],
)
def test_capacity_reports_counts_but_does_not_refuse_a_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str, value: int
) -> None:
    monkeypatch.setattr(f"maxd.store.reports.{limit}", value)
    app, _, headers, _ = service(tmp_path)
    first, second = report(), report()
    url = f"/v1/reports/{first['id']}"
    with cast(httpx.Client, TestClient(app)) as client:
        assert client.put(url, headers=headers, json=first).status_code == 201
        rejected = client.put(f"/v1/reports/{second['id']}", headers=headers, json=second)
        assert rejected.status_code == 507
        assert rejected.json() == {"detail": {"open_reports": 1, "screenshot_bytes": 12}}
        assert client.put(url, headers=headers, json=first).status_code == 200
        assert not (tmp_path / "reports" / f"{second['id']}.jpg").exists()


def test_simultaneous_retries_only_create_one_report(tmp_path: Path) -> None:
    app, _, local, paired = service(tmp_path)
    first = report()
    url = f"/v1/reports/{first['id']}"

    async def scenario() -> list[int]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            results = await asyncio.gather(
                client.put(url, headers=local, json=first),
                client.put(url, headers=paired, json=first),
                client.put(url, headers=paired, json=first),
            )
            return [result.status_code for result in results]

    assert sorted(asyncio.run(scenario())) == [200, 200, 201]
    assert len(list((tmp_path / "reports").iterdir())) == 1


@pytest.mark.parametrize("kind", ["combined_events", "event_count", "screenshot_bytes"])
def test_input_limits_reject_without_persisting(tmp_path: Path, kind: str) -> None:
    app, _, headers, _ = service(tmp_path)
    body = report()
    event = {"kind": "decode", "at": body["created_at"], "type": "x", "coding_path": "é" * 300}
    if kind == "combined_events":
        body |= {"events": [event] * 60, "previous_session_events": [event] * 60}
    elif kind == "event_count":
        body |= {"events": [event] * 201}
    else:
        too_large = b"\xff\xd8\xff" + b"x" * (4 * 1024 * 1024 - 2)
        body |= {"screenshot_jpeg": base64.b64encode(too_large).decode("ascii")}
    path = f"/v1/reports/{body['id']}"
    with cast(httpx.Client, TestClient(app)) as client:
        rejected = client.put(path, headers=headers, json=body)
        assert rejected.status_code == 422
        assert rejected.json() == {"detail": "Invalid problem report."}
        assert not (tmp_path / "reports").exists()
        assert (
            client.put(path, headers=headers, json=report() | {"id": body["id"]}).status_code == 201
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"conversation_id": "x" * 65},
        {"app_version": ""},
        {"app_build": ""},
        {"os_version": ""},
        {"device_model": ""},
        {"api_version": 0},
    ],
)
def test_report_metadata_bounds(tmp_path: Path, changes: dict[str, object]) -> None:
    app, _, headers, _ = service(tmp_path)
    body = report() | changes
    with cast(httpx.Client, TestClient(app)) as client:
        response = client.put(f"/v1/reports/{body['id']}", headers=headers, json=body)
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid problem report."}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("method", "not-an-http-verb"),
        ("route", "/" + "x" * 200),
        ("error_code", "x" * 65),
    ],
)
def test_http_event_metadata_bounds(tmp_path: Path, field: str, value: str) -> None:
    app, _, headers, _ = service(tmp_path)
    body = report()
    event: dict[str, object] = {
        "kind": "http",
        "at": body["created_at"],
        "method": "GET",
        "route": "/v1/version",
        "status": 200,
        "ms": 4,
    }
    event[field] = value
    body["events"] = [event]
    with cast(httpx.Client, TestClient(app)) as client:
        response = client.put(f"/v1/reports/{body['id']}", headers=headers, json=body)
    assert response.status_code == 422


def test_replay_equates_missing_and_null_optional_fields(tmp_path: Path) -> None:
    app, _, local, paired = service(tmp_path)
    body = report() | {"screenshot_jpeg": None}
    url = f"/v1/reports/{body['id']}"
    event: dict[str, object] = {
        "kind": "http",
        "at": body["created_at"],
        "method": "GET",
        "route": "/v1/version",
        "status": 200,
        "ms": 4,
    }
    body["events"] = [event]
    unset = {k: v for k, v in body.items() if v is not None}
    with cast(httpx.Client, TestClient(app)) as client:
        assert client.put(url, headers=local, json=unset).status_code == 201
        body["events"] = [event | {"error_code": None}]
        response = client.put(url, headers=paired, json=body)
        assert response.status_code == 200 and response.json() == {"id": body["id"]}


def test_http_event_keeps_request_id_for_log_correlation(tmp_path: Path) -> None:
    app, settings, _, paired = service(tmp_path)
    body = report()
    key = UUID(str(body["id"]))
    request = str(uuid4())
    event: dict[str, object] = {
        "kind": "http",
        "at": body["created_at"],
        "method": "GET",
        "route": "/v1/version",
        "status": 200,
        "ms": 4.0,
        "error_code": None,
        "request_id": request,
    }
    body["events"] = [event]
    with cast(httpx.Client, TestClient(app)) as client:
        response = client.put(f"/v1/reports/{key}", headers=paired, json=body)
    assert response.status_code == 201
    stored = ReportStore(settings.database_path, settings.data_dir / "reports").show(key)
    assert stored is not None
    assert stored.as_json()["events"] == [event]


@pytest.mark.parametrize(
    ("platform", "screen"),
    [
        ("ios", "profile.approvals"),
        ("ios", "profile.live"),
        ("ios", "profile.schedules"),
        ("ios", "profile.identity"),
        ("macos", "inspector.approvals"),
    ],
)
def test_report_preserves_the_visible_panel_name(
    tmp_path: Path, platform: str, screen: str
) -> None:
    """Task 595: the report must round-trip the open segment, not a generic profile."""
    app, settings, local, paired = service(tmp_path)
    body = report() | {"platform": platform, "screen": screen}
    key = UUID(str(body["id"]))
    with cast(httpx.Client, TestClient(app)) as client:
        response = client.put(
            f"/v1/reports/{key}", headers=paired if platform == "ios" else local, json=body
        )
    assert response.status_code == 201
    stored = ReportStore(settings.database_path, settings.data_dir / "reports").show(key)
    assert stored is not None
    assert stored.as_json()["screen"] == screen


def test_named_export_scope_is_bound_to_the_actual_listener(tmp_path: Path) -> None:
    """A local identity on the tailnet remains restricted to its own reports (task 658)."""
    app, settings, local, paired = service(tmp_path)
    store = ReportStore(settings.database_path, settings.data_dir / "reports")
    own, other = report(), report()

    def register(surface: ASGIApp, listener: DiagnosticsListener) -> None:
        assert isinstance(surface, FastAPI)

        @surface.get("/test-diagnostic-selection/{key}")
        def select(key: UUID, device: Annotated[Device, Depends(require_device)]) -> Response:
            picked = select_diagnostic_report(store, key, device, listener)
            return Response(status_code=204 if picked is not None else 404)

    register(app.local, "mac")
    register(app.tailnet, "tailnet")

    async def scenario() -> None:
        transport = httpx.ASGITransport(app=app)
        async with (
            httpx.AsyncClient(
                transport=transport, base_url=f"http://127.0.0.1:{settings.port}"
            ) as mac,
            httpx.AsyncClient(
                transport=transport, base_url=f"http://127.0.0.1:{settings.tailnet_port}"
            ) as tail,
        ):
            assert (
                await mac.put(f"/v1/reports/{own['id']}", headers=local, json=own)
            ).status_code == 201
            assert (
                await tail.put(f"/v1/reports/{other['id']}", headers=paired, json=other)
            ).status_code == 201
            own_route = f"/test-diagnostic-selection/{own['id']}"
            other_route = f"/test-diagnostic-selection/{other['id']}"
            assert (await tail.get(own_route, headers=local)).status_code == 204
            assert (await tail.get(other_route, headers=local)).status_code == 404
            assert (await mac.get(other_route, headers=local)).status_code == 204
            assert (await mac.get(own_route, headers=paired)).status_code == 404
            assert (await tail.get(other_route, headers=paired)).status_code == 204

    asyncio.run(scenario())
