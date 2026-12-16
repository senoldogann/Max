"""Contract corrections that only make the schema tell the truth (task 757)."""

from maxd.json_types import JsonObject
from support.api_compat import NEW_APP, OLD_APP, classify
from support.api_compat_toys import NO_OPEN, both, operation, required, schema


def test_a_local_defs_ref_matches_the_same_root_component() -> None:
    proof: JsonObject = {
        "type": "object",
        "properties": {
            "challenge_id": {"type": "string"},
            "signature": {"type": "string"},
        },
        "required": ["challenge_id", "signature"],
    }
    local_body: JsonObject = required({"proof": {"anyOf": [{"$ref": "#/$defs/ProofBody"}]}})
    local_body["$defs"] = {"ProofBody": proof}
    root_body = required({"proof": {"anyOf": [{"$ref": "#/components/schemas/ProofBody"}]}})
    base = schema(
        {"/v1/thing": {"post": operation({"type": "object"}, local_body, None)}},
        {"ProofBody": proof},
    )
    head = schema(
        {"/v1/thing": {"post": operation({"type": "object"}, root_body, None)}},
        {"ProofBody": proof},
    )
    assert classify(base, head, NO_OPEN) == []


def test_an_empty_json_response_corrected_to_bytes_is_compatible() -> None:
    base = schema(
        {
            "/v1/attachments/{attachment_id}": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {"application/json": {"schema": {}}},
                        }
                    }
                }
            }
        },
        {},
    )
    head = schema(
        {
            "/v1/attachments/{attachment_id}": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "bytes",
                            "content": {"*/*": {"schema": {"type": "string", "format": "binary"}}},
                        }
                    }
                }
            }
        },
        {},
    )
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def test_a_200_replay_with_the_201_body_is_compatible() -> None:
    answer: JsonObject = {
        "description": "ok",
        "content": {"application/json": {"schema": {}}},
    }
    path = "/v1/things"
    base = schema({path: {"put": {"responses": {"201": answer}}}}, {})
    head = schema({path: {"put": {"responses": {"200": answer, "201": answer}}}}, {})
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def test_a_200_replay_with_another_body_is_not_excused() -> None:
    created: JsonObject = {
        "description": "created",
        "content": {"application/json": {"schema": {}}},
    }
    replay: JsonObject = {
        "description": "replayed",
        "content": {"application/json": {"schema": {"type": "object"}}},
    }
    path = "/v1/things"
    base = schema({path: {"put": {"responses": {"201": created}}}}, {})
    head = schema({path: {"put": {"responses": {"200": replay, "201": created}}}}, {})
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}
