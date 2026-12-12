"""The upgrade test's HTTP client for one engine (task 364).

Standard library only, public HTTP API only: it runs against the OLD
build too, so it imports nothing from maxd and speaks the API version the
engine itself reports.
"""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from upgrade_json import Json, JsonObject, as_object, integer, parse

TIMEOUT_SECONDS = 30.0


class ApiError(RuntimeError):
    """The engine answered a request with an HTTP error, or never reached a wanted state."""


def http_json(method: str, url: str, body: JsonObject | None, headers: dict[str, str]) -> Json:
    """One HTTP request with a JSON body and reply; an HTTP error raises ApiError."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    for name, value in headers.items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw: bytes = response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        raise ApiError(f"{method} {url} -> {error.code}: {detail}") from error
    return parse(raw.decode())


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


def connect(base_url: str, token: str) -> Client:
    """Ask the engine for its version first; every later request sends that API version."""
    root = base_url.rstrip("/")
    version = as_object(
        http_json("GET", root + "/v1/version", None, {"Authorization": f"Bearer {token}"})
    )
    return Client(root, token, integer(version, "api_version"), version)
