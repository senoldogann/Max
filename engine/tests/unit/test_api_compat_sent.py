"""Unit tests: the contract gate's always-sent response field rules
(task 530). Found by the board: ``ScheduleOut.required`` left out six
fields the engine always sends and the Swift ``Schedule`` requires, so
a response field added with a default read as compatible for the new
app with the old engine."""

from maxd.json_types import JsonObject
from maxd.response_model import SENT_REQUIRED_KEY, SENT_REQUIRED_VALUE
from support.api_compat import NEW_APP, OLD_APP, classify
from support.api_compat_toys import NO_OPEN, get, object_schema, post

_FLAG = "GET /v1/things response 200.flag"


def _stamped(schema: JsonObject) -> JsonObject:
    info = schema["info"]
    assert isinstance(info, dict)
    info[SENT_REQUIRED_KEY] = SENT_REQUIRED_VALUE
    return schema


def _verdicts(base: JsonObject, head: JsonObject, optional: frozenset[str]) -> dict[str, str]:
    return {item.pair: item.verdict for item in classify(base, head, NO_OPEN, optional)}


def test_a_required_response_field_added_breaks_the_new_app() -> None:
    base = _stamped(get(object_schema({"id": {"type": "string"}}, ["id"], {})))
    flag: JsonObject = {"type": "boolean", "default": False}
    head = _stamped(
        get(object_schema({"id": {"type": "string"}, "flag": flag}, ["flag", "id"], {}))
    )
    assert _verdicts(base, head, frozenset()) == {OLD_APP: "compatible", NEW_APP: "breaking"}


def test_a_field_the_new_app_reads_as_optional_is_compatible() -> None:
    """The capability flag case (task 526): listed in HEAD's MaxKit."""
    base = _stamped(get(object_schema({"id": {"type": "string"}}, ["id"], {})))
    flag: JsonObject = {"type": "boolean", "default": False}
    head = _stamped(
        get(object_schema({"id": {"type": "string"}, "flag": flag}, ["flag", "id"], {}))
    )
    verdicts = _verdicts(base, head, frozenset({_FLAG}))
    assert verdicts == {OLD_APP: "compatible", NEW_APP: "compatible"}
    details = {item.detail for item in classify(base, head, NO_OPEN, frozenset({_FLAG}))}
    assert details == {f"{_FLAG}: field added (required; the new app reads it as optional)"}


def test_the_list_excuses_only_a_response_field() -> None:
    """A request field the old engine forbids stays breaking, listed or not."""
    base = post(object_schema({"id": {"type": "string"}}, ["id"], {"additionalProperties": False}))
    head = post(
        object_schema(
            {"id": {"type": "string"}, "flag": {"type": "boolean"}},
            ["id"],
            {"additionalProperties": False},
        )
    )
    listed = frozenset({"POST /v1/things request.flag"})
    assert _verdicts(base, head, listed)[NEW_APP] == "breaking"


def _became_required(
    base_stamp: bool, head_stamp: bool, *, listed: frozenset[str], optional: frozenset[str]
) -> dict[str, str]:
    flag: JsonObject = {"type": "boolean", "default": False}
    base = get(object_schema({"id": {"type": "string"}, "flag": flag}, ["id"], {}))
    head = get(object_schema({"id": {"type": "string"}, "flag": flag}, ["flag", "id"], {}))
    differences = classify(
        _stamped(base) if base_stamp else base,
        _stamped(head) if head_stamp else head,
        NO_OPEN,
        optional,
        listed,
    )
    return {item.pair: item.verdict for item in differences}


_LISTED = frozenset({_FLAG})
_NONE: frozenset[str] = frozenset()


def test_a_measured_field_re_baselined_onto_the_stamp_is_no_change() -> None:
    """The newest stable tag predates the stamp: a field measured as
    always sent reads optional there and required in HEAD, same wire."""
    verdicts = _became_required(False, True, listed=_LISTED, optional=_NONE)
    assert verdicts == {OLD_APP: "compatible", NEW_APP: "compatible"}


def test_an_unmeasured_field_becoming_required_still_breaks() -> None:
    """Review of task 530, finding 1: only the measured fields are
    excused, so a field the old engine omitted that HEAD now marks
    required stays breaking even before the first stamped tag."""
    verdicts = _became_required(False, True, listed=_NONE, optional=_NONE)
    assert verdicts == {OLD_APP: "compatible", NEW_APP: "breaking"}


def test_the_measured_list_expires_with_the_stamp() -> None:
    """Once the baseline carries the stamp, optional means the old
    engine may omit the field, so the list no longer applies."""
    verdicts = _became_required(True, True, listed=_LISTED, optional=_NONE)
    assert verdicts == {OLD_APP: "compatible", NEW_APP: "breaking"}
    verdicts = _became_required(False, False, listed=_LISTED, optional=_NONE)
    assert verdicts == {OLD_APP: "compatible", NEW_APP: "breaking"}


def test_a_field_the_new_app_reads_as_optional_may_become_required() -> None:
    """Review of task 530, finding 5: the new app's optional list
    excuses a field becoming required as it excuses one added."""
    verdicts = _became_required(True, True, listed=_NONE, optional=_LISTED)
    assert verdicts == {OLD_APP: "compatible", NEW_APP: "compatible"}
