"""The shared message-pictures fixture: one JSON file both sides parse.

The Swift picture tests decode the same file into ``MessageOut`` and
map its image attachments onto the bubble (task 623), so the client's
attachment shape and the engine's cannot drift apart.
"""

import json
from pathlib import Path

from maxd.api.responses import MessageOut

FIXTURE = (
    Path(__file__).parents[3]
    / "apps"
    / "MaxKit"
    / "Tests"
    / "MaxKitTests"
    / "Fixtures"
    / "messages-with-pictures.json"
)


def test_shared_fixture_validates_as_engine_messages() -> None:
    messages = [MessageOut.model_validate(row) for row in json.loads(FIXTURE.read_text())]
    drawn = messages[0].attachments[0]
    assert drawn.kind == "image"
    assert drawn.name == "drawing.png"
    assert (drawn.width, drawn.height) == (1024, 768)
    # A reply with no text carries its picture alone, beside files
    # that are not images.
    assert messages[1].text == ""
    assert [row.kind for row in messages[1].attachments] == ["image", "pdf", "text"]
    # The field is optional on the wire: a message without it is
    # a message with no attachments.
    assert messages[2].attachments == []
