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
  ``boolean`` field or as a features name: one in ``VERSION_FEATURES``, or
  one the version route adds beside them when the engine enables it
  (``TEACH_FEATURE``, a ``"skills"`` literal). Their schema is
  ``list[str]``, so the names are read from the engine's source, not from
  ``openapi.json`` (``version_features`` and ``conditional_features``);
- the baseline engine does not report it: no field of that name on its
  version answer and no such name in its ``VERSION_FEATURES``. A
  capability the old engine already reports would let the new app call a
  route that engine does not serve.

A route no app calls at all is compatible for both pairs too: the newer
app never sends it either. Those routes are ``NOT_CALLED`` in
``engine/scripts/decode_fixture_table.py``, with a reason each, and
tests/unit/test_decode_fixture_table.py proves against every MaxKit source
that no client call site builds one. Once the app calls such a route, it
leaves ``NOT_CALLED`` and moves to ``guarded-routes.json`` with its
capability, and the client method checks the capability before it sends.

Anything else keeps the old verdict for that pair: breaking without an API
version bump. The older app's pair is always compatible: it does not know
the route. Every function here is pure; the gate test reads the files.
"""

import ast
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import cast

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
    """The guarded-routes list from HEAD and both engines' capabilities.

    ``not_called`` holds the routes (``"METHOD /path"``) no app calls,
    from HEAD's decode-fixture table.
    """

    entries: Mapping[str, str] = field(default_factory=dict[str, str])
    head: Capabilities = Capabilities()
    baseline: Capabilities = Capabilities()
    not_called: frozenset[str] = frozenset()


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


_LIST_BUILDERS = frozenset({"list", "tuple", "sorted"})


def _feature_items(node: ast.expr, literals: set[str], names: set[str]) -> None:
    """Collect the string literals and constant names ``node`` can list."""
    match node:
        case ast.Constant(value=str() as text):
            literals.add(text)
        case ast.Name(id=name):
            if name != "VERSION_FEATURES":
                names.add(name)
        case ast.Starred(value=value):
            _feature_items(value, literals, names)
        case ast.List(elts=items) | ast.Tuple(elts=items):
            for item in items:
                _feature_items(item, literals, names)
        case ast.IfExp(body=body, orelse=orelse):
            _feature_items(body, literals, names)
            _feature_items(orelse, literals, names)
        case ast.BinOp(left=left, op=ast.Add(), right=right):
            _feature_items(left, literals, names)
            _feature_items(right, literals, names)
        case ast.Call(func=ast.Name(id=builder), args=[argument], keywords=[]) if (
            builder in _LIST_BUILDERS
        ):
            _feature_items(argument, literals, names)
        case _:
            raise AssertionError(
                f"VersionOut(features=...) holds {ast.unparse(node)!r}, which the gate cannot read"
            )


def conditional_features(source: str) -> tuple[frozenset[str], frozenset[str]] | None:
    """What the version route lists in ``features`` beside ``VERSION_FEATURES``.

    Reads the ``features=`` argument of the module's one ``VersionOut(...)``
    call and returns its string literals (``"skills"``) and the constant
    names it lists (``TEACH_FEATURE``), whether or not a condition adds
    them. The condition of an ``a if c else b`` is not read. None when the
    module builds no ``VersionOut`` with ``features``; anything other than
    lists, stars, conditionals, ``list(...)`` and names fails here.
    """
    found: list[ast.expr] = [
        keyword.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "VersionOut"
        for keyword in node.keywords
        if keyword.arg == "features"
    ]
    if not found:
        return None
    assert len(found) == 1, "more than one VersionOut(features=...) call; read each one"
    literals: set[str] = set()
    names: set[str] = set()
    _feature_items(found[0], literals, names)
    return frozenset(literals), frozenset(names)


def string_constant(source: str, name: str) -> str | None:
    """The string literal a module-level ``name = "..."`` assigns, if any."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        elif isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            assert isinstance(value, ast.Constant) and isinstance(value.value, str), (
                f"{name} is not a string literal"
            )
            return value.value
    return None


def imported_from(source: str, name: str) -> str | None:
    """The absolute module a ``from module import name`` reads ``name`` from."""
    for node in ast.parse(source).body:
        if (
            isinstance(node, ast.ImportFrom)
            and node.level == 0
            and node.module
            and any(alias.name == name and alias.asname is None for alias in node.names)
        ):
            return node.module
    return None


def resolve_features(
    source: str, found: tuple[frozenset[str], frozenset[str]], read_module: Callable[[str], str]
) -> frozenset[str]:
    """The feature names ``conditional_features`` found, constants resolved.

    A name is a string constant in ``source`` itself or imported from the
    module ``read_module`` returns the source of; any other name fails, so
    a feature the gate cannot spell is never read as none.
    """
    literals, names = found
    resolved = set(literals)
    for name in sorted(names):
        value = string_constant(source, name)
        if value is None:
            module = imported_from(source, name)
            assert module is not None, f"features lists {name}, neither defined nor imported"
            value = string_constant(read_module(module), name)
            assert value is not None, f"{module} defines no string constant {name}"
        resolved.add(value)
    return frozenset(resolved)


def not_called_routes(source: str) -> frozenset[str]:
    """``NOT_CALLED``'s routes from the decode-fixture table's source.

    Read as a literal, so the table stays a dict of ``(method, template)``
    to a reason; anything else fails here instead of reading as empty.
    """
    for node in ast.parse(source).body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "NOT_CALLED"
            and node.value is not None
        ):
            table: object = ast.literal_eval(node.value)
            assert isinstance(table, dict), "NOT_CALLED is not a dict literal"
            routes: set[str] = set()
            for key in cast(dict[object, object], table):
                assert isinstance(key, tuple), f"NOT_CALLED key {key!r} is not (method, path)"
                parts = cast(tuple[object, ...], key)
                assert len(parts) == 2 and parts[0] in _METHODS and isinstance(parts[1], str), (
                    f"NOT_CALLED key {key!r} is not (method, path)"
                )
                routes.add(f"{parts[0]} {parts[1]}")
            return frozenset(routes)
    raise AssertionError("the decode-fixture table defines no NOT_CALLED")


def listed_and_not_called(guards: Guards) -> list[str]:
    """Routes the list says the app calls and the table says it does not."""
    return sorted(set(guards.entries) & guards.not_called)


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
    if capability is None and route in guards.not_called:
        return both(
            "compatible", "compatible", f"{route}: route added (no app calls it: NOT_CALLED)"
        )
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
