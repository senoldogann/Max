"""One engine lifecycle, with distinct routes on the two loopback sockets."""

import socket
from contextlib import ExitStack
from dataclasses import dataclass

import uvicorn
from starlette.types import ASGIApp, Receive, Scope, Send

from maxd.settings import DEFAULT_HOST, Settings


@dataclass(frozen=True, slots=True)
class Listeners:
    local: ASGIApp
    tailnet: ASGIApp
    tailnet_port: int

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        bound = scope.get("server")
        app = self.tailnet if bound is not None and bound[1] == self.tailnet_port else self.local
        await app(scope, receive, send)


async def serve_listeners(settings: Settings, local: ASGIApp, tailnet: ASGIApp) -> None:
    app = Listeners(local, tailnet, settings.tailnet_port)
    # The proxy identity does not rewrite ASGI client/server addresses.
    config = uvicorn.Config(app, interface="asgi3", proxy_headers=False, log_config=None)
    with ExitStack() as stack:
        sockets: list[socket.socket] = []
        for port in (settings.port, settings.tailnet_port):
            listener = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((DEFAULT_HOST, port))
            sockets.append(listener)
        await uvicorn.Server(config).serve(sockets=sockets)
