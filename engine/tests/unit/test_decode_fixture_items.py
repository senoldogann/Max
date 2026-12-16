"""Task 883: one synthesised message per item type, every key filled.

Found in dot's audit of #1016: no decode fixture carried a rich item, so
``message_draft`` sending ``to`` as a string passed CI and failed every
shipped app's history decode.
"""

import json
import sys
from pathlib import Path

REPO = Path(__file__).parents[3]
sys.path.insert(0, str(REPO / "engine/scripts"))
from decode_fixture_items import item_fixtures  # noqa: E402
from upgrade_json import Json, as_object, parse  # noqa: E402


def test_every_item_type_gets_a_message_with_every_key(tmp_path: Path) -> None:
    head = as_object(parse((REPO / "engine/openapi.json").read_text()))
    row: Json = {"id": "message-1", "role": "assistant", "text": "t"}

    entries = item_fixtures({"messages": [row]}, "[MessageOut]", head, tmp_path)

    types = (
        "cards",
        "question",
        "page",
        "mail_draft",
        "mail_reply",
        "message_draft",
        "office_file",
    )
    assert [entry["route"] for entry in entries] == [
        f"item messages [].items[].type={kind}" for kind in types
    ]
    assert all(entry["source"] == "synthesised" for entry in entries)
    draft = json.loads((tmp_path / "synth-messages-item-message-draft.json").read_text())
    [message] = draft
    assert message["id"] == "message-1" and message["items_schema"] == 1
    assert message["items"] == [
        {
            "id": "fixture",
            "type": "message_draft",
            "fallback": "fixture",
            "to": ["fixture"],
            "preview": "fixture",
        }
    ]
    mail = json.loads((tmp_path / "synth-messages-item-mail-draft.json").read_text())
    assert set(mail[0]["items"][0]) == {
        *("id", "type", "fallback", "subject", "to", "preview", "message_id"),
    }
