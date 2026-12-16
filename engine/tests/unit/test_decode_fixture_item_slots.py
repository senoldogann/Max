"""Task 883: item enum slots synthesise a whole item inside a list.

Found when the decode-fixtures job failed on #1047: the ``[].items[].action``
and ``[].items[].format`` slots (task 836, #1027) wrote ``items`` as a bare
``{"action": ...}`` object, which no app decodes as a message's item list.
"""

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parents[3]
sys.path.insert(0, str(REPO / "engine/scripts"))
import decode_fixture_synth as synth  # noqa: E402
from decode_fixture_table import ENUM_SLOTS  # noqa: E402
from upgrade_json import Json, as_object, parse  # noqa: E402


def test_item_slots_carry_a_whole_item_of_the_declaring_type(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    head = as_object(parse((REPO / "engine/openapi.json").read_text()))
    slots = [slot for slot in ENUM_SLOTS if slot.field.startswith("[].items[].")]
    assert {slot.field for slot in slots} >= {"[].items[].action", "[].items[].format"}
    monkeypatch.setattr(synth, "ENUM_SLOTS", slots)
    row: Json = {"id": "message-1", "run_state": "done"}

    entries, _coverage = synth.enum_fixtures(
        {"messages": [row]}, {"messages": "[MessageOut]"}, head, tmp_path
    )

    assert entries
    for entry in entries:
        [message] = json.loads((tmp_path / str(entry["file"])).read_text())
        [item] = message["items"]
        assert message["items_schema"] == 1
        assert {"id", "type", "fallback", "action", "format"} <= set(item)
        assert item["type"] == "office_file"
