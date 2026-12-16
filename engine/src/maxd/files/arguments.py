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
    # An office call's content is the document's text (task 865).
    "office_file": ("word", "excel", "powerpoint", "cells", "sheet", "old", "new"),
}


def stored_arguments(tool: str, arguments_json: str | None) -> str | None:
    """``arguments_json`` as stored: a file text field becomes ``<field>_length``.

    Arguments that are not a JSON object carry no path to keep, so a file
    tool's are dropped whole rather than stored as they came.
    """
    fields = _TEXT_FIELDS.get(tool)
    if fields is None or arguments_json is None:
        return arguments_json
    try:
        parsed = cast(JsonValue, json.loads(arguments_json))
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    arguments: JsonObject = dict(parsed)
    for field in fields:
        value = arguments.pop(field, None)
        if isinstance(value, str):
            arguments[f"{field}_length"] = len(value)
        elif value is not None:
            arguments[f"{field}_length"] = len(json.dumps(value, ensure_ascii=False))
    return json.dumps(arguments, ensure_ascii=False)
