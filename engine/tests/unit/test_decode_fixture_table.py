"""The decode-fixture table covers what MaxKit calls and reads.

A route MaxKit starts calling, a response enum value the engine
adds, or an error pair the app starts wording must each fail here
until the table names a fixture for it. The routes are extracted
from the MaxClient call sites and the enum values from the
committed schema, never restated by hand.
"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).parents[3]
sys.path.insert(0, str(REPO / "engine" / "scripts"))
from decode_fixture_table import (  # noqa: E402
    ENUM_SLOTS,
    NOT_CALLED,
    POLICY_ERROR_CODES,
    ROUTES,
    RUN_ERROR_CODES,
    RUN_ERROR_PAIRS,
)
from upgrade_json import Json, as_object, parse  # noqa: E402

# Every MaxKit source is scanned, so a call site in a new file is
# found without listing the file here.
CLIENT_SOURCES = sorted((REPO / "apps/MaxKit/Sources").rglob("*.swift"))
_METHODS = {"get": "GET", "post": "POST", "put": "PUT", "patch": "PATCH", "delete": "DELETE"}


def _called_routes() -> set[tuple[str, str]]:
    """(method, template) for every MaxClient call site."""
    called: set[tuple[str, str]] = set()
    for path in CLIENT_SOURCES:
        source = path.read_text()
        pattern = r'(?:method:\s*)?\.(get|post|put|patch|delete),\s*path:\s*"([^"]+)"'
        for match in re.finditer(pattern, source):
            called.add((_METHODS[match.group(1)], _template(match.group(2))))
        for match in re.finditer(r'download\(path:\s*"([^"]+)"', source):
            # A download is a GET whose body the app saves, not decodes.
            called.add(("GET", _template(match.group(1))))
        built = list(re.finditer(r'path\s*=\s*"(v1/[^"]+)"', source))
        for index, match in enumerate(built):
            # A call site that builds its path first (the policy
            # category patch, the attachment upload and read): the
            # method is the one the following call passes that path
            # with, read from the call and never assumed, so a PUT
            # or GET built this way is not read as a PATCH the
            # engine does not serve (task 574).
            end = built[index + 1].start() if index + 1 < len(built) else len(source)
            call = re.search(
                r"(?:method:\s*)?\.(get|post|put|patch|delete),\s*path:\s*path\b",
                source[match.end() : end],
            )
            assert call is not None, f"{path}: the built path {match.group(1)} is never called with"
            called.add((_METHODS[call.group(1)], _template(match.group(1))))
    return called


def test_the_scan_sees_a_download_call_site() -> None:
    """Found merging main into the export-and-erase branch (task 457): the
    archive download is built by ``download(path:)``, which the scan missed,
    so ``GET /v1/privacy/export`` sat in NOT_CALLED while the app called it
    and the contract gate excused it without a capability guard."""
    assert ("GET", "/v1/privacy/export") in _called_routes()


def _template(path: str) -> str:
    parts: list[str] = []
    for part in path.split("/"):
        if part.startswith("\\("):
            parts.append("{id}")
        else:
            parts.append(part)
    return "/" + "/".join(parts)


def _normalised(template: str) -> str:
    return re.sub(r"\{[^}]+\}", "{id}", template)


def test_every_route_maxkit_calls_has_a_fixture_row() -> None:
    rows = {(route.method, _normalised(route.template)) for route in ROUTES}
    missing = _called_routes() - rows
    assert not missing, (
        f"MaxKit calls {sorted(missing)} with no decode-fixture row; "
        "add the route to decode_fixture_table.ROUTES and capture it"
    )


def _schema_paths() -> dict[str, Json]:
    schema = as_object(parse((REPO / "engine" / "openapi.json").read_text()))
    return as_object(schema["paths"])


def _schema_components() -> dict[str, Json]:
    schema = as_object(parse((REPO / "engine" / "openapi.json").read_text()))
    return as_object(as_object(schema["components"])["schemas"])


def test_every_schema_route_is_called_or_named_not_called() -> None:
    rows = {(route.method, route.template) for route in ROUTES}
    for template, operations in _schema_paths().items():
        for method in as_object(operations):
            key = (method.upper(), template)
            assert key in rows or key in NOT_CALLED, (
                f"{key} is in the schema but neither captured nor named "
                "in NOT_CALLED with its reason"
            )
    for key in NOT_CALLED:
        assert key not in rows, f"{key} is both captured and named not called"


def test_no_maxkit_call_site_builds_a_not_called_route() -> None:
    """The contract gate calls a route in NOT_CALLED compatible for the new
    app with an old engine because the app never sends it (PR #530:
    ``POST /v1/runs/{run_id}/resume``); a call site for one fails here,
    and the route moves to guarded-routes.json with its capability."""
    not_called = {(method, _normalised(template)) for method, template in NOT_CALLED}
    built = _called_routes() & not_called
    assert not built, f"MaxKit builds {sorted(built)}, which NOT_CALLED says no app calls"


def _response_enum_fields() -> dict[tuple[str, str], set[str]]:
    """(route name, field) -> values, for every 2xx response enum."""
    components = _schema_components()
    by_route = {(route.method, route.template): route.name for route in ROUTES}
    fields: dict[tuple[str, str], set[str]] = {}

    def walk(node: Json, route: str, field: str) -> None:
        if not isinstance(node, dict):
            return
        ref = node.get("$ref")
        if isinstance(ref, str):
            walk(components[ref.rsplit("/", 1)[-1]], route, field)
            return
        enum = node.get("enum")
        if isinstance(enum, list):
            fields.setdefault((route, field), set()).update(
                value for value in enum if isinstance(value, str)
            )
            return
        for key in ("anyOf", "oneOf"):
            options = node.get(key)
            if isinstance(options, list):
                for option in options:
                    walk(option, route, field)
                return
        if node.get("type") == "array":
            walk(node.get("items"), route, field + "[]")
            return
        properties = node.get("properties")
        if isinstance(properties, dict):
            for name, child in properties.items():
                walk(child, route, f"{field}.{name}" if field else f".{name}")

    for template, operations in _schema_paths().items():
        for method, operation in as_object(operations).items():
            route = by_route.get((method.upper(), template))
            if route is None:
                continue
            for code, response in as_object(as_object(operation)["responses"]).items():
                if not code.startswith("2"):
                    continue
                content = as_object(response).get("content")
                media = as_object(content).get("application/json") if content else None
                if isinstance(media, dict) and "schema" in media:
                    walk(media["schema"], route, "")
    return fields


# A field read through several routes is covered once, on the list
# or read route whose fixture the slot names; the other routes
# return the same model. Each alias names that covering fixture.
_ALIASES = {
    "conversations-create": "conversations",
    "conversation": "conversations",
    "conversation-rename": "conversations",
    "conversation-approval-mode": "conversations",
    "approval-decision": "approvals",
    "goal-create": "goals",
    "goal-update": "goals",
    "schedule-create": "schedules",
    "schedule-update": "schedules",
    "schedule-approval-mode": "schedules",
    "policy-category": "policy",
    "policy-never-ask": "policy",
    "permission-request": "permissions",
    "policy-site-rule": "policy",
    "memory-write": "memory",
    "message-send-queued": "message-send",
    "message-draft": "message-draft-send",
    "message-draft-edit": "message-draft-send",
    "message-draft-discard": "message-draft-send",
    "secret-save": "secret-requests",
    "secret-cancel": "secret-requests",
    "ideas-refresh": "message-send",
    "run-resume": "message-send",
    "browser-teach-start": "browser-teach",
    "browser-teach-stop": "browser-teach",
    "browser-teach-discard": "browser-teach",
    "browser-teach-save": "browser-teach",
    "push-preference-set": "push-preferences",
}


def test_every_response_enum_value_has_a_fixture_slot() -> None:
    slots = {(slot.fixture, slot.field): set(slot.values) for slot in ENUM_SLOTS}
    for (route, field), values in sorted(_response_enum_fields().items()):
        fixture = _ALIASES.get(route, route)
        # A single-object route's field is the list fixture's row field.
        candidates = [field, f"[]{field}"] if field.startswith(".") else [field]
        covered = next(
            (
                slots[(fixture, candidate)]
                for candidate in candidates
                if (fixture, candidate) in slots
            ),
            None,
        )
        assert covered is not None, (
            f"{route} response field {field} has no enum slot; add it to "
            "decode_fixture_table.ENUM_SLOTS so a fixture carries each value"
        )
        assert values <= covered, (
            f"{route} response field {field} gained {sorted(values - covered)} "
            "with no fixture; add the value to its enum slot"
        )


def test_error_fixtures_cover_the_pairs_the_app_words() -> None:
    # The codes are in MaxKitCore, the copy that words each pair in MaxKit (task 651).
    source = (REPO / "apps/MaxKit/Sources/MaxKitCore/API/RunErrors.swift").read_text() + (
        REPO / "apps/MaxKit/Sources/MaxKit/API/RunErrorText.swift"
    ).read_text()
    codes = set(re.findall(r'static let \w+ = Self\(rawValue: "([^"]+)"\)', source))
    codes.discard("cached_caption")
    assert codes == set(RUN_ERROR_CODES), (
        f"the app words {sorted(codes)} but the error fixtures cover {sorted(RUN_ERROR_CODES)}"
    )
    pairs = {(code, kind) for code, kind in re.findall(r'case \(\.(\w+), "([^"]+)"\)', source)}
    wire = {
        "quota": "quota",
        "interrupted": "interrupted",
        "timedOut": "timed_out",
        "unavailable": "unavailable",
    }
    expected = {(wire[code], kind) for code, kind in pairs}
    assert expected == set(RUN_ERROR_PAIRS), (
        f"the app words pairs {sorted(expected)} but the error fixtures "
        f"cover {sorted(RUN_ERROR_PAIRS)}"
    )


def test_policy_error_fixtures_cover_the_named_reasons() -> None:
    source = (REPO / "apps/MaxKit/Sources/MaxKit/API/MaxClientError.swift").read_text()
    reasons = set(re.findall(r'case \w+ = "([^"]+)"', source))
    assert reasons == set(POLICY_ERROR_CODES), (
        f"the app formats {sorted(reasons)} but the policy error "
        f"fixtures cover {sorted(POLICY_ERROR_CODES)}"
    )


def test_the_swift_decode_test_decodes_every_table_type() -> None:
    source = (REPO / "apps/MaxKit/Tests/MaxKitTests/DecodeFixturesTests.swift").read_text()
    for route in ROUTES:
        if route.kind == "json":
            assert f'case "{route.swift_type}"' in source, (
                f"DecodeFixturesTests has no decode case for {route.swift_type} "
                f"({route.method} {route.template})"
            )
