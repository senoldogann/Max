"""Classify app/engine contract differences between two OpenAPI schemas (task 365).

The baseline is the build installed on the owner's devices: the
newest ``stable-*`` tag's own committed ``engine/openapi.json``,
read with ``git show`` by the gate test; HEAD is this checkout's
``engine/openapi.json``. Every difference is classified for both
supported pairs (old app/new engine and new app/old engine), because
one bump covers both. Comparison is per route and direction after
resolving ``$ref``, never by component name, so a renamed schema
with the same fields is noise. ``title``, ``description`` and
``examples`` are ignored as schema annotations (never as field
names); ``required``, ``enum`` and ``anyOf`` compare as sets.
Anything unrecognised is ``unclassified``: it fails the gate and
cannot be accepted in ``accepted-breaking-changes.md``; extend the
classifier with a rule and a test instead.

What this gate cannot see, so green never reads as "compatible"
(the one place this list lives; docs and failure messages point
here): a changed meaning with the same type (``timed_out`` gaining
chat/tidy/text-job timeouts), the live socket's binary frames and
close codes (its JSON messages are ``engine/live-schema.json``,
compared by ``classify_live`` once a stable tag carries that file;
task 391), error statuses and codes (401, 403
``needs_device_proof``/``needs_device_key``, 426, ``X-Max-API``),
and omitted versus null. A route added is compatible for the new
app with the old engine only behind a capability the app declares in
``guarded-routes.json`` (support.api_compat_guarded, task 526); the gate
trusts MaxKit's per-entry test for the guard itself and cannot see a
second caller that skips it. A value added to a request enum (a parameter or a request
body field) is likewise compatible for both pairs: an older app
only sends values that already existed, and a newer app sends the
new value only where the engine serves it; removing a request
value still breaks the old app, and response values keep their
open-fields rule.

An untagged union becoming a discriminated one is visible but
over-strict: it reports unclassified until a rule exists. Only
tagged builds are a
supported pair; a second breaking change after a bump and before
the next tag is excused by that bump, correct while only
``stable-*`` builds reach devices.
"""

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_guarded as _g
from support import api_compat_rules as _r
from support import api_compat_schema as _s
from support import api_compat_walk as _w
from support.api_compat_rules import NEW_APP, OLD_APP, Context, Difference, Direction

__all__ = ["NEW_APP", "OLD_APP", "Difference", "api_version_of", "classify", "classify_live"]


def classify(
    baseline: JsonObject,
    head: JsonObject,
    open_response_fields: frozenset[str],
    new_app_optional: frozenset[str] = frozenset(),
    *,
    guards: _g.Guards = _g.NO_GUARDS,
) -> list[Difference]:
    """Every difference between the schemas, classified for both pairs.

    ``open_response_fields`` names response fields the baseline app
    reads openly, proven by the baseline build's own test; the list
    comes from the baseline tag, never HEAD (review item 12).
    ``new_app_optional`` names response fields HEAD's app decodes as
    optional, from HEAD. ``guards`` excuses an added
    route for the new app (task 526); the default excuses none.
    """
    context = Context(
        _s.schemas(baseline),
        _s.schemas(head),
        open_response_fields,
        new_app_optional,
        guards.head.features - guards.baseline.features - guards.baseline.fields,
    )
    differences: list[Difference] = []
    base_paths = _s.obj(baseline.get("paths"))
    head_paths = _s.obj(head.get("paths"))
    for path in sorted(set(base_paths) | set(head_paths)):
        base_ops = _s.obj(base_paths.get(path))
        head_ops = _s.obj(head_paths.get(path))
        for method in sorted(set(base_ops) | set(head_ops)):
            route = f"{method.upper()} {path}"
            if method not in head_ops:
                differences += _r.both("breaking", "compatible", f"{route}: route removed")
            elif method not in base_ops:
                differences += _g.route_added(route, guards)
            else:
                differences += _operation(
                    context, route, _s.obj(base_ops[method]), _s.obj(head_ops[method])
                )
    return differences


#: The live schema's sections, with the direction each message travels:
#: a client message is a request the old engine may refuse, a server
#: message a response the old app may not decode.
_LIVE_SECTIONS: tuple[tuple[str, str, Direction], ...] = (
    ("client_messages", "client", "request"),
    ("server_messages", "server", "response"),
)

_LIVE_KEYS = {"info", "components", *(section for section, _side, _direction in _LIVE_SECTIONS)}


def classify_live(
    baseline: JsonObject, head: JsonObject, open_response_fields: frozenset[str]
) -> list[Difference]:
    """Every difference between two live-socket schemas (task 391).

    ``engine/live-schema.json`` names each JSON message of
    ``/v1/live``; a message present in both compares field by field
    through the same walk and rules as an OpenAPI operation, client
    messages in the request direction and server messages in the
    response direction. A message only in HEAD or only in the
    baseline classifies like a union member added or removed in
    that direction: a new client message breaks the new app against
    the old engine, which answers it with an error; a new server
    message breaks the old app, which cannot decode it. An
    open-response-fields entry names a server field the baseline
    app reads openly by its ``where`` here, for example
    ``GET /v1/live server LiveHandOverReplyMessage.control``.
    """
    context = Context(_s.schemas(baseline), _s.schemas(head), open_response_fields)
    differences: list[Difference] = []
    for key in sorted((set(baseline) | set(head)) - _LIVE_KEYS):
        differences += _r.both(
            "unclassified", "unclassified", f"GET /v1/live: {key} changed (unrecognised)"
        )
    for section, side, direction in _LIVE_SECTIONS:
        base_messages = _s.obj(baseline.get(section))
        head_messages = _s.obj(head.get(section))
        for name in sorted(set(base_messages) | set(head_messages)):
            where = f"GET /v1/live {side} {name}"
            if name not in head_messages:
                differences += _r.both(
                    "breaking" if direction == "request" else "compatible",
                    "compatible" if direction == "request" else "breaking",
                    f"{where}: message removed",
                )
            elif name not in base_messages:
                differences += _r.both(
                    "compatible" if direction == "request" else "breaking",
                    "breaking" if direction == "request" else "compatible",
                    f"{where}: message added",
                )
            else:
                differences += _w.schema(
                    context,
                    where,
                    direction,
                    base_messages[name],
                    head_messages[name],
                    frozenset(),
                )
    return differences


def api_version_of(schema: JsonObject) -> int | None:
    """The schema's ``info.x-max-api-version``, or None before it existed."""
    value = _s.obj(schema.get("info")).get("x-max-api-version")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _media(where: str, base: set[str], head: set[str]) -> list[Difference]:
    """Media types as key sets (item 5): a change where both sides
    declare a body is unclassified until a rule exists."""
    if not base or not head or base == head:
        return []
    return _r.both(
        "unclassified", "unclassified", f"{where}: media types {sorted(base)} -> {sorted(head)}"
    )


def _empty_schema(schema: JsonValue) -> bool:
    return isinstance(schema, dict) and not schema


def _binary_schema(schema: JsonValue) -> bool:
    return (
        isinstance(schema, dict)
        and schema.get("type") == "string"
        and schema.get("format") == "binary"
    )


def _binary_response_described(base: JsonValue, head: JsonValue) -> bool:
    """An empty JSON response corrected to describe its bytes (task 757)."""
    return (
        _s.response_media(base) == {"application/json"}
        and "application/json" not in _s.response_media(head)
        and bool(_s.response_media(head))
        and _empty_schema(_s.response_schema(base))
        and _binary_schema(_s.response_schema(head))
    )


def _replay_status_added(status: str, base: JsonObject, head: JsonObject) -> bool:
    """A 200 replay status documented with the 201 answer's body (task 757)."""
    if status != "200" or "201" not in base or "201" not in head:
        return False
    created = head["201"]
    replay = head[status]
    return (
        _s.response_media(base["201"]) == _s.response_media(created)
        and _s.response_schema(base["201"]) == _s.response_schema(created)
        and _s.response_media(created) == _s.response_media(replay)
        and _s.response_schema(created) == _s.response_schema(replay)
    )


def _operation(
    context: Context, route: str, base: JsonObject, head: JsonObject
) -> list[Difference]:
    differences = _parameters(context, route, base, head)
    differences += _media(f"{route} request", _s.request_media(base), _s.request_media(head))
    base_body = _s.body_schema(base)
    head_body = _s.body_schema(head)
    if base_body is None and head_body is not None:
        differences += _r.both("breaking", "compatible", f"{route} request: body added")
    elif base_body is not None and head_body is None:
        differences += _r.both("compatible", "breaking", f"{route} request: body removed")
    elif base_body is not None and head_body is not None:
        differences += _w.schema(
            context, f"{route} request", "request", base_body, head_body, frozenset()
        )
    if "requestBody" in base and "requestBody" in head:
        base_required = _s.obj(base.get("requestBody")).get("required") is True
        head_required = _s.obj(head.get("requestBody")).get("required") is True
        if base_required != head_required:
            differences += _r.required_changed(f"{route} request body", "request", head_required)
    base_responses = _s.obj(base.get("responses"))
    head_responses = _s.obj(head.get("responses"))
    for status in sorted(set(base_responses) | set(head_responses)):
        where = f"{route} response {status}"
        if status not in head_responses:
            differences += _r.both("breaking", "compatible", f"{where}: status removed")
            continue
        if status not in base_responses:
            if _replay_status_added(status, base_responses, head_responses):
                differences += _r.both("compatible", "compatible", f"{where}: replay status added")
            else:
                differences += _r.both("compatible", "breaking", f"{where}: status added")
            continue
        if _binary_response_described(base_responses[status], head_responses[status]):
            differences += _r.both("compatible", "compatible", f"{where}: bytes body described")
            continue
        differences += _media(
            where,
            _s.response_media(base_responses[status]),
            _s.response_media(head_responses[status]),
        )
        base_schema = _s.response_schema(base_responses[status])
        head_schema = _s.response_schema(head_responses[status])
        if base_schema is None and head_schema is None:
            continue
        if base_schema is None or head_schema is None:
            differences += _r.both(
                "unclassified", "unclassified", f"{where}: body appeared or vanished"
            )
            continue
        differences += _w.schema(context, where, "response", base_schema, head_schema, frozenset())
    return differences


def _parameters(
    context: Context, route: str, base: JsonObject, head: JsonObject
) -> list[Difference]:
    def by_name(operation: JsonObject) -> dict[str, JsonObject]:
        params = [_s.obj(param) for param in _s.arr(operation.get("parameters"))]
        return {f"{p.get('in')}:{p.get('name')}": p for p in params}

    differences: list[Difference] = []
    base_params, head_params = by_name(base), by_name(head)
    for key in sorted(set(base_params) | set(head_params)):
        where = f"{route} parameter {key}"
        if key not in head_params:
            # The old app still sends it; its meaning is lost (item 3).
            differences += _r.both("breaking", "compatible", f"{where}: removed")
            continue
        if key not in base_params:
            required = bool(head_params[key].get("required"))
            differences += _r.both(
                "breaking" if required else "compatible",
                "compatible",
                f"{where}: added{' (required)' if required else ''}",
            )
            continue
        if bool(base_params[key].get("required")) != bool(head_params[key].get("required")):
            differences += _r.required_changed(
                where, "request", bool(head_params[key].get("required"))
            )
        base_schema = _s.normalise(
            _s.deep_resolve(
                base_params[key].get("schema") or {}, context.baseline_components, frozenset()
            )
        )
        head_schema = _s.normalise(
            _s.deep_resolve(
                head_params[key].get("schema") or {}, context.head_components, frozenset()
            )
        )
        if base_schema == head_schema:
            continue
        base_plain = {k: v for k, v in _s.obj(base_schema).items() if k != "default"}
        head_plain = {k: v for k, v in _s.obj(head_schema).items() if k != "default"}
        if _s.is_array_of(head_plain, base_plain):
            # Scalar -> array of it still accepts the old value; the
            # reverse does not (review item 3).
            differences += _r.both("compatible", "compatible", f"{where}: scalar became array")
            continue
        differences += _w.schema(context, where, "request", base_schema, head_schema, frozenset())
    return differences
