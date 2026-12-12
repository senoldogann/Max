"""One engine lifecycle, with distinct routes on the two loopback sockets."""

import logging
import socket
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from time import perf_counter
from uuid import UUID

import uvicorn
from starlette.datastructures import Headers
from starlette.routing import Match, Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from maxd.api.settings import RestartSignal
from maxd.diagnostics.current import request_id_of, write_line
from maxd.diagnostics.lines import RequestAnswered
from maxd.settings import DEFAULT_HOST, Settings

logger = logging.getLogger(__name__)
_MUTATIONS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
#: The methods a sink line may name; TRACE and CONNECT answer no request of ours.
_SINK_METHODS: frozenset[str] = frozenset(
    {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
)
_KNOWN_METHODS = _MUTATIONS | {"GET", "HEAD", "OPTIONS", "TRACE", "CONNECT"}


class McpTransportRoute(Route):
    """Expose the matched ASGI route to logging; transport is not an owner action."""

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        match, child_scope = super().matches(scope)
        if match is not Match.NONE:
            child_scope["route"] = self
        return match, child_scope


def _route_template(route: object, status: int) -> str:
    if isinstance(route, Route):
        return route.path
    return "<unmatched>" if status == 404 else "<unrouted>"


def _sink_route(route: object) -> str:
    """The sink's route value: the matched route's template, or ``<other>``."""
    if isinstance(route, Route):
        return route.path
    return "<other>"


def _sink_answer(scope: Scope, status: int, started: float) -> None:
    """One ``request_answered`` line per request, whatever its method or status.

    The raw path is never written: a path can carry an id, and the report is a
    closed set of fields. A request with no id, or with a method the sink does
    not know, leaves no line.
    """
    method = scope["method"]
    request_id = request_id_of(Headers(scope=scope).get("x-max-request-id"))
    if request_id is None or method not in _SINK_METHODS:
        return
    write_line(
        RequestAnswered(
            request_id,
            method,
            _sink_route(scope.get("route")),
            status,
            round((perf_counter() - started) * 1000, 3),
            None,
        )
    )


def _log_response(scope: Scope, status: int, started: float) -> None:
    _sink_answer(scope, status, started)
    method = scope["method"]
    route = scope.get("route")
    if status < 500 and (method not in _MUTATIONS or isinstance(route, McpTransportRoute)):
        return
    extra: dict[str, object] = {
        "method": method if method in _KNOWN_METHODS else "OTHER",
        "path": _route_template(route, status),
        "status": status,
        "duration_ms": round((perf_counter() - started) * 1000, 3),
    }
    raw = Headers(scope=scope).get("x-max-request-id")
    if raw is not None and len(raw) == 36:
        with suppress(ValueError):
            extra["request_id"] = str(UUID(raw))
    logger.log(logging.WARNING if status >= 500 else logging.INFO, "http_request", extra=extra)


async def _log_http(app: ASGIApp, scope: Scope, receive: Receive, send: Send) -> None:
    started = perf_counter()

    async def send_with_log(message: Message) -> None:
        # Time to headers, not the lifetime of a stream. This also sees the
        # 500 response emitted by FastAPI's outer error middleware.
        if message["type"] == "http.response.start":
            _log_response(scope, message["status"], started)
        await send(message)

    await app(scope, receive, send_with_log)


@dataclass(frozen=True, slots=True)
class Listeners:
    local: ASGIApp
    tailnet: ASGIApp
    tailnet_port: int

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        bound = scope.get("server")
        app = self.tailnet if bound is not None and bound[1] == self.tailnet_port else self.local
        if scope["type"] == "http":
            await _log_http(app, scope, receive, send)
        else:
            await app(scope, receive, send)


def _attach_restart(local: ASGIApp, server: uvicorn.Server) -> None:
    """Let ``PUT /v1/settings`` stop this server; launchd starts it again."""
    signal = getattr(getattr(local, "state", None), "restart_signal", None)

    def stop() -> None:
        server.should_exit = True

    if isinstance(signal, RestartSignal):
        signal.attach(stop)


async def serve_listeners(settings: Settings, local: ASGIApp, tailnet: ASGIApp) -> None:
    with ExitStack() as stack:
        sockets: list[socket.socket] = []
        for port in (settings.port, settings.tailnet_port):
            listener = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((DEFAULT_HOST, port))
            sockets.append(listener)
        await serve_sockets(sockets, settings.tailnet_port, local, tailnet)


async def serve_sockets(
    sockets: list[socket.socket], tailnet_port: int, local: ASGIApp, tailnet: ASGIApp
) -> None:
    """Serve both apps on sockets that are already bound; ``tailnet_port`` picks the phone's."""
    app = Listeners(local, tailnet, tailnet_port)
    # The proxy identity does not rewrite ASGI client/server addresses.
    config = uvicorn.Config(
        app,
        interface="asgi3",
        proxy_headers=False,
        log_config=None,
        access_log=False,
        # Bound the wait for open SSE/WebSocket connections before the
        # lifespan runs, so a client that stays connected cannot hold
        # shutdown (and every update restart) open indefinitely.
        timeout_graceful_shutdown=2,
    )
    server = uvicorn.Server(config)
    _attach_restart(local, server)
    await server.serve(sockets=sockets)
