"""The upgrade test's HTTP client for one engine (task 364).

Standard library only, public HTTP API only: it runs against the OLD
build too, so it imports nothing from maxd. The shell passes the API
version the matching app expects (read from that checkout's
ApiCompatibility.swift) and connect refuses an engine that reports
another one, the app's health verdict; without an expectation it speaks
the version the engine reports.
"""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from upgrade_json import Json, JsonObject, as_object, integer, optional_text, parse

TIMEOUT_SECONDS = 30.0


class ApiError(RuntimeError):
    """The engine answered a request with an HTTP error, or never reached a wanted state.

    ``status`` is the HTTP status when the engine answered one, so a
    caller that tolerates a missing route can tell a 404 from a
    broken engine without parsing the message.
    """

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def http_json(method: str, url: str, body: JsonObject | None, headers: dict[str, str]) -> Json:
    """One HTTP request with a JSON body and reply; an HTTP error raises ApiError."""
    return http_status_json(method, url, body, headers)[1]


def http_status_json(
    method: str, url: str, body: JsonObject | None, headers: dict[str, str]
) -> tuple[int, Json]:
    """http_json with the status code, for replies whose code is the answer."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    for name, value in headers.items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw: bytes = response.read()
            status: int = response.status
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        raise ApiError(f"{method} {url} -> {error.code}: {detail}", status=error.code) from error
    return status, parse(raw.decode())


@dataclass(frozen=True)
class Client:
    """One engine over HTTP, as the local device, at the API version it reports."""

    base_url: str
    token: str
    api_version: int
    version: JsonObject

    def headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "X-Max-API": str(self.api_version)}

    def request(
        self, method: str, path: str, body: JsonObject | None, headers: dict[str, str]
    ) -> Json:
        merged = self.headers(self.token) | headers
        return http_json(method, self.base_url + path, body, merged)

    def get(self, path: str) -> Json:
        return self.request("GET", path, None, {})

    def post(self, path: str, body: JsonObject) -> Json:
        return self.request("POST", path, body, {})


def build_matches(version: JsonObject, expected_build: str) -> bool:
    """The app's build-match rule (EngineBuild.swift engineReportMatches):
    the reported build id when the engine reports one, else its version."""
    reported = optional_text(version, "engine_build")
    if reported is not None:
        return reported == expected_build
    return optional_text(version, "engine_version") == expected_build


def connect(base_url: str, token: str, expect_api: int) -> Client:
    """Ask the engine for its version first; every later request sends that
    API version. An engine reporting another version than the app
    expects is refused here, as the app refuses it
    (EngineHealthCheck.verify)."""
    root = base_url.rstrip("/")
    version = as_object(
        http_json("GET", root + "/v1/version", None, {"Authorization": f"Bearer {token}"})
    )
    api_version = integer(version, "api_version")
    if api_version != expect_api:
        raise ApiError(
            f"engine reports api_version {api_version}, the app expects {expect_api}; "
            "the app would refuse this engine and roll it back"
        )
    return Client(root, token, api_version, version)
