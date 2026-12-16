"""Request-body compatibility checks: required flags, plain-text bodies,
and the narrow guarded-bound exemption (task 756)."""

from maxd.json_types import JsonObject
from support.api_compat import NEW_APP, OLD_APP, classify
from support.api_compat_toys import NO_OPEN, both, operation, required, schema


def _body_post(
    body: JsonObject | None,
    *,
    required_body: bool | None = None,
    media: str = "application/json",
) -> JsonObject:
    request_body: JsonObject = {"content": {media: {"schema": body}}}
    if required_body is not None:
        request_body["required"] = required_body
    return schema(
        {
            "/v1/things": {
                "post": {
                    "requestBody": request_body,
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
        {},
    )


def test_an_optional_request_body_becoming_required_breaks_the_old_app() -> None:
    base = _body_post({"type": "object"}, required_body=False)
    head = _body_post({"type": "object"}, required_body=True)
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    assert "POST /v1/things request body: became required" in {
        item.detail for item in classify(base, head, NO_OPEN)
    }
    assert both(head, base) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_a_text_plain_request_body_bound_is_compared() -> None:
    base = _body_post({"type": "string", "maxLength": 100}, required_body=False, media="text/plain")
    narrowed = _body_post(
        {"type": "string", "maxLength": 50}, required_body=False, media="text/plain"
    )
    widened = _body_post(
        {"type": "string", "maxLength": 200}, required_body=False, media="text/plain"
    )
    assert both(base, narrowed) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    assert both(base, widened) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def _messages_post(text: JsonObject) -> JsonObject:
    body = required({"text": text})
    path = "/v1/conversations/{conversation_id}/messages"
    return schema({path: {"post": operation({"type": "object"}, body, None)}}, {})


def test_the_guarded_messages_text_exemption_is_only_the_empty_minimum() -> None:
    guarded = both(
        _messages_post({"type": "string", "minLength": 1}),
        _messages_post({"type": "string", "minLength": 0}),
    )
    assert guarded == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}

    widened_maximum = both(
        _messages_post({"type": "string", "minLength": 1, "maxLength": 100}),
        _messages_post({"type": "string", "minLength": 1, "maxLength": 200}),
    )
    assert widened_maximum == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}

    other_minimum = both(
        _messages_post({"type": "string", "minLength": 2}),
        _messages_post({"type": "string", "minLength": 1}),
    )
    assert other_minimum == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}
