"""The committed live-socket schema matches the message models (task 391).

``engine/live-schema.json`` is the live socket's half of the accepted
API contract, beside ``openapi.json``: any drift from the models in
``maxd.live.messages`` fails here, and an intended change regenerates
the file with ``scripts/generate_live_schema.py``. The contract gate
then compares the committed file against the stable baseline.
"""

import json
from pathlib import Path
from typing import cast

from maxd.api.auth import API_VERSION
from maxd.json_types import JsonObject
from maxd.live.messages import CLIENT_MESSAGES, SERVER_MESSAGES, live_schema


def _generated() -> JsonObject:
    schema = live_schema()
    # scripts/generate_live_schema.py stamps the API version into
    # info; mirror it so the committed file compares equal.
    cast(JsonObject, schema["info"])["x-max-api-version"] = API_VERSION
    return schema


def test_committed_live_schema_matches_the_generated_one() -> None:
    committed_path = Path(__file__).parents[2] / "live-schema.json"
    committed = cast(JsonObject, json.loads(committed_path.read_text(encoding="utf-8")))
    assert committed == _generated(), (
        "engine/live-schema.json differs from the schema the message models generate.\n"
        "If this change is intended, run "
        "`uv run python scripts/generate_live_schema.py` from engine/ and commit "
        "the regenerated live-schema.json with the change. A breaking difference "
        "against the stable baseline additionally needs the API version bumped; "
        "the contract gate test names it."
    )


def test_live_schema_names_every_message() -> None:
    schema = _generated()
    assert list(cast(JsonObject, schema["client_messages"])) == [
        model.__name__ for model in CLIENT_MESSAGES
    ]
    assert list(cast(JsonObject, schema["server_messages"])) == [
        model.__name__ for model in SERVER_MESSAGES
    ]
    assert cast(JsonObject, schema["info"])["x-max-api-version"] == API_VERSION
