"""Write the live socket's message schema to a JSON file, offline.

Usage: ``uv run python scripts/generate_live_schema.py [output_path]``.
``/v1/live`` is a WebSocket, so FastAPI leaves it out of
``openapi.json``; this file beside it is the socket's half of the
contract the gate compares against the stable baseline (task 391).
"""

import json
import sys
from pathlib import Path

from maxd.api.auth import API_VERSION
from maxd.live.messages import live_schema

DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "live-schema.json"


def main(output_path: Path) -> None:
    """Generate the schema from the message models and write it out."""
    schema = live_schema()
    # The API version rides in the schema the way it rides in
    # openapi.json, so one bump covers both halves of the contract.
    info = schema["info"]
    assert isinstance(info, dict)
    info["x-max-api-version"] = API_VERSION
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {output_path}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT)
