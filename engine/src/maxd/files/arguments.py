"""Keep file contents out of stored tool calls: Activity holds the path and a length.

Every tool call is stored with its arguments (``arguments_json``), and the
apps read them back as the run's steps. A ``file_write``'s content and a
``file_edit``'s old and new text are the owner's file contents, so each is
stored as its length in characters instead (docs/architecture/hands.md,
"Activity").
"""

import json
from typing import cast

from maxd.json_types import JsonObject, JsonValue

#: The argument fields that carry a file's text, per tool.
_TEXT_FIELDS: dict[str, tuple[str, ...]] = {
    "file_write": ("content",),
    "file_edit": ("old", "new"),
}

#: The argument fields that carry a document's spec, per tool: the owner's text
#: too, so each is stored as the length of its JSON instead.
_SPEC_FIELDS: dict[str, tuple[str, ...]] = {
    "office_create": ("document", "workbook", "presentation"),
    "office_edit": ("document", "workbook", "presentation"),
}


def stored_arguments(tool: str, arguments_json: str | None) -> str | None:
    """``arguments_json`` as stored: a file text field becomes ``<field>_length``.

    Arguments that are not a JSON object carry no path to keep, so a file
    tool's are dropped whole rather than stored as they came.
    """
    fields = _TEXT_FIELDS.get(tool)
    specs = _SPEC_FIELDS.get(tool)
    if (fields is None and specs is None) or arguments_json is None:
        return arguments_json
    try:
        parsed = cast(JsonValue, json.loads(arguments_json))
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    arguments: JsonObject = dict(parsed)
    for field in fields or ():
        value = arguments.pop(field, None)
        if isinstance(value, str):
            arguments[f"{field}_length"] = len(value)
    for field in specs or ():
        value = arguments.pop(field, None)
        if isinstance(value, dict):
            arguments[f"{field}_length"] = len(json.dumps(value, ensure_ascii=False))
    return json.dumps(arguments, ensure_ascii=False)
