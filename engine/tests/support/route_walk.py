"""Enumerate every route an engine app serves, wherever FastAPI keeps it.

On the installed FastAPI, ``include_router`` adds an ``_IncludedRouter``
wrapper to ``app.routes``; the real routes sit under its
``original_router.routes``. Routes added to ``app.router`` directly sit at
the top level, next to the WebSocket and MCP transport routes. The walk
refuses a route type it does not know, so a new kind of route cannot hide
from the device-gate test.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import (
    APIRoute,
    APIWebSocketRoute,
    _IncludedRouter,  # pyright: ignore[reportPrivateUsage] -- the only handle on included routes
)
from starlette.routing import BaseRoute

from maxd.api.listeners import McpTransportRoute

type RouteKind = Literal["http", "websocket", "mcp"]
type RoutePlace = Literal["top", "included"]


@dataclass(frozen=True, slots=True)
class FoundRoute:
    """One served route: which app, where it sits, and what it answers."""

    surface: str
    place: RoutePlace
    kind: RouteKind
    method: str
    path: str
    route: BaseRoute


def walk_app(surface: str, app: FastAPI) -> list[FoundRoute]:
    """Every route of ``app``, one entry per HTTP method."""
    return _walk(surface, app.routes, "top", "")


def _walk(
    surface: str, routes: Sequence[BaseRoute], place: RoutePlace, prefix: str
) -> list[FoundRoute]:
    found: list[FoundRoute] = []
    for route in routes:
        found.extend(_entries(surface, route, place, prefix))
    return found


def _entries(surface: str, route: BaseRoute, place: RoutePlace, prefix: str) -> list[FoundRoute]:
    if isinstance(route, _IncludedRouter):
        context = route.include_context
        if context.dependencies:
            # Include-level dependencies do not show in route.dependant; the
            # structural check would have to read them here first.
            raise AssertionError(f"{surface}: include-level dependencies are not walked yet")
        return _walk(surface, route.original_router.routes, "included", prefix + context.prefix)
    if isinstance(route, APIRoute):
        if not route.methods:
            raise AssertionError(f"{surface}: {route.path} answers no HTTP method")
        return [
            FoundRoute(surface, place, "http", method, prefix + route.path, route)
            for method in sorted(route.methods)
        ]
    if isinstance(route, APIWebSocketRoute):
        return [FoundRoute(surface, place, "websocket", "WS", prefix + route.path, route)]
    if isinstance(route, McpTransportRoute):
        return [FoundRoute(surface, place, "mcp", "MCP", prefix + route.path, route)]
    raise AssertionError(f"{surface}: unknown route type {type(route).__name__}")


def reaches(dependant: Dependant, call: Callable[..., object]) -> bool:
    """Whether ``call`` runs as a dependency anywhere under ``dependant``."""
    return dependant.call is call or any(reaches(child, call) for child in dependant.dependencies)
