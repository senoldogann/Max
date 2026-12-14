"""Routes the apps call only behind a capability on ``GET /v1/version`` (task 526).

The API version stays at 3, so a route added at the same version must be
safe for both pairs. The older app never calls it. The newer app calls it
only when the engine reports the route's capability, so an older engine,
which does not report it, never sees the call. The classifier cannot read
the app's code, so the app declares the guard: ``guarded-routes.json`` in
MaxKit's resources, read from HEAD, names each guarded route
(``"METHOD /path"``) with its capability, and a MaxKit test
(``GuardedRoutesTests``) proves per entry that the one client method that
builds the request sends nothing without it.

An added route is compatible for the new app with the old engine only when
all three hold:

- the list names the route;
- the capability is reported by HEAD's version answer, either as a plain
  ``boolean`` field or as a name in ``VERSION_FEATURES`` (the strings the
  engine lists in ``features``; their schema is ``list[str]``, so the names
  are read from the engine's source, not from ``openapi.json``);
- the baseline engine does not report it: no field of that name on its
  version answer and no such name in its ``VERSION_FEATURES``. A
  capability the old engine already reports would let the new app call a
  route that engine does not serve.

Anything else keeps the old verdict for that pair: breaking without an API
version bump. The older app's pair is always compatible: it does not know
the route. Every function here is pure; the gate test reads the files.
"""

import ast
from collections.abc import Mapping
from dataclasses import dataclass, field

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_schema as _s
from support.api_compat_rules import Difference, both

VERSION_ROUTE = "/v1/version"
_METHODS = frozenset({"GET", "PUT", "POST", "PATCH", "DELETE"})


@dataclass(frozen=True)
class Capabilities:
    """What one engine's version answer can report.

    ``fields`` is every field of the answer, ``booleans`` the plain boolean
    ones among them, and ``features`` the names the engine lists in
    ``features``.
    """

    fields: frozenset[str] = frozenset()
    booleans: frozenset[str] = frozenset()
    features: frozenset[str] = frozenset()

    def reports(self, capability: str) -> bool:
        """Whether this engine can report ``capability`` at all."""
        return capability in self.fields or capability in self.features


@dataclass(frozen=True)
class Guards:
    """The guarded-routes list from HEAD and both engines' capabilities."""

    entries: Mapping[str, str] = field(default_factory=dict[str, str])
    head: Capabilities = Capabilities()
    baseline: Capabilities = Capabilities()


#: No list: every added route is breaking for the new app with the old engine.
NO_GUARDS = Guards()


def parse_entries(value: JsonValue) -> dict[str, str]:
    """The list as route -> capability, or an assertion naming the bad entry."""
    assert isinstance(value, list), "guarded-routes.json is not a JSON array"
    entries: dict[str, str] = {}
    for entry in value:
        assert isinstance(entry, dict) and set(entry) == {"route", "capability"}, (
            f"guarded-routes.json entry {entry!r} needs exactly route and capability"
        )
        route, capability = entry["route"], entry["capability"]
        assert isinstance(route, str) and isinstance(capability, str) and capability, (
            f"guarded-routes.json entry {entry!r} has a non-string route or capability"
        )
        method, _, path = route.partition(" ")
        assert method in _METHODS and path.startswith("/v1/"), (
            f"guarded-routes.json route {route!r} is not 'METHOD /v1/...'"
        )
        assert route not in entries, f"guarded-routes.json lists {route} twice"
        entries[route] = capability
    return entries


def unknown_routes(entries: Mapping[str, str], head: JsonObject) -> list[str]:
    """Listed routes HEAD's schema does not serve: a typo guards nothing."""
    paths = _s.obj(head.get("paths"))
    unknown: list[str] = []
    for route in sorted(entries):
        method, _, path = route.partition(" ")
        if method.lower() not in _s.obj(paths.get(path)):
            unknown.append(route)
    return unknown


def version_features(source: str) -> frozenset[str] | None:
    """The string names of ``VERSION_FEATURES`` in a module's source.

    None when the module assigns no such name. Only a tuple or list of
    string literals is read; anything else is an assertion, so a refactor
    that builds the names another way fails here instead of reading empty.
    """
    for node in ast.parse(source).body:
        target: ast.expr | None = None
        if isinstance(node, ast.AnnAssign):
            target, value = node.target, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        else:
            continue
        if not isinstance(target, ast.Name) or target.id != "VERSION_FEATURES":
            continue
        assert isinstance(value, ast.Tuple | ast.List), "VERSION_FEATURES is not a literal tuple"
        names = [item.value for item in value.elts if isinstance(item, ast.Constant)]
        assert len(names) == len(value.elts) and all(isinstance(n, str) for n in names), (
            "VERSION_FEATURES holds something other than string literals"
        )
        return frozenset(str(name) for name in names)
    return None


def version_answer(schema: JsonObject) -> JsonObject:
    """``GET /v1/version``'s 200 body, every ``$ref`` resolved."""
    operation = _s.obj(_s.obj(_s.obj(schema.get("paths")).get(VERSION_ROUTE)).get("get"))
    response = _s.obj(operation.get("responses")).get("200")
    body = _s.response_schema(response) if response is not None else None
    if body is None:
        return {}
    return _s.obj(_s.deep_resolve(body, _s.schemas(schema), frozenset()))


def capabilities(schema: JsonObject, features: frozenset[str]) -> Capabilities:
    """What ``schema``'s version answer reports, with the engine's feature names."""
    properties = _s.obj(version_answer(schema).get("properties"))
    booleans = frozenset(
        name for name, value in properties.items() if _s.obj(value).get("type") == "boolean"
    )
    return Capabilities(frozenset(properties), booleans, features)


def route_added(route: str, guards: Guards) -> list[Difference]:
    """A route HEAD serves and the baseline does not, for both pairs."""
    capability = guards.entries.get(route)
    if capability is None:
        return both(
            "compatible",
            "breaking",
            f"{route}: route added, not listed in guarded-routes.json",
        )
    if guards.baseline.reports(capability):
        return both(
            "compatible",
            "breaking",
            f"{route}: route added behind {capability!r}, which the baseline engine "
            "already reports",
        )
    if capability in guards.head.booleans or capability in guards.head.features:
        return both("compatible", "compatible", f"{route}: route added (guarded by {capability!r})")
    return both(
        "compatible",
        "breaking",
        f"{route}: route added behind {capability!r}, which is neither a boolean "
        "nor a features name on HEAD's GET /v1/version",
    )
