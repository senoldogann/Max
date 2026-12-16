"""Synthesised messages carrying one item of each type (task 883).

The seeded engine stores no rich items, so no live fixture carries one.
Each item type the schema's union declares gets a message whose single
item fills every key the type declares. The app decodes every item type
into one struct, so a new type that reuses a key with another JSON shape
(``message_draft`` sent ``to`` as a string where ``mail_draft`` sends a
list) fails the baseline app's decode here instead of the owner's history.
"""

import copy
import json
from pathlib import Path

from decode_fixture_schema import as_fixture_object, item_rows, schema_row
from upgrade_json import Json, JsonObject

Entry = dict[str, Json]


def item_fixtures(
    bodies: dict[str, Json], swift_type: str, openapi: JsonObject, out: Path
) -> list[Entry]:
    """One messages fixture per item type, marked synthesised."""
    captured = bodies.get("messages")
    rows = captured if isinstance(captured, list) and captured else schema_row(openapi, "messages")
    first = rows[0] if isinstance(rows, list) and rows else rows
    base = as_fixture_object(first, "messages", "[0]")
    entries: list[Entry] = []
    for item_type, item in item_rows(openapi).items():
        message: JsonObject = copy.deepcopy(base)
        message["items"] = [item]
        message["items_schema"] = 1
        name = f"synth-messages-item-{item_type.replace('_', '-')}"
        (out / f"{name}.json").write_text(json.dumps([message], indent=2) + "\n")
        entries.append(
            {
                "name": name,
                "file": f"{name}.json",
                "route": f"item messages [].items[].type={item_type}",
                "swift_type": swift_type,
                "kind": "json",
                "source": "synthesised",
                "status": 200,
            }
        )
    return entries
