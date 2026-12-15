"""Write the engine OpenAPI schema to a JSON file, offline.

Usage: ``uv run python scripts/generate_openapi.py [output_path]``.
The schema feeds the Swift model generation; nobody mirrors it by hand.
"""

import json
import sys
import tempfile
from pathlib import Path

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.response_model import SENT_REQUIRED_KEY, SENT_REQUIRED_VALUE
from maxd.settings import Settings

DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "openapi.json"


def main(output_path: Path) -> None:
    """Generate the schema from a throwaway app and write it out."""
    with tempfile.TemporaryDirectory() as temp_dir:
        app = create_app(Settings(data_dir=Path(temp_dir)), None)
        schema = app.openapi()
    # The API version rides in the schema so a MaxKit test can assert
    # ClientVersion.current equals it without the Python gate ever
    # parsing Swift (task 365).
    schema["info"]["x-max-api-version"] = API_VERSION
    # Response fields the engine always sends are required (task 530).
    schema["info"][SENT_REQUIRED_KEY] = SENT_REQUIRED_VALUE
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {output_path}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT)
