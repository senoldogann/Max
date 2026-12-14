"""Write Max's migrated schema fixture to its checked-in file.

Usage, from ``engine/``: ``uv run python scripts/generate_schema_fixture.py``.
``tests/unit/test_migrations_schema.py`` fails until the fixture matches the code.
"""

import sqlite3
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
# The harness lives with the tests, which pytest puts on the path the same way.
sys.path.insert(0, str(ENGINE / "tests"))

from maxd.store import db  # noqa: E402
from support.schema_fixture import fixture_text  # noqa: E402

FIXTURE = ENGINE / "tests" / "fixtures" / "schema.sql"


def main() -> None:
    """Migrate a fresh in-memory database and write its fixture."""
    with sqlite3.connect(":memory:") as connection:
        db.migrate(connection)
        text = fixture_text(connection)
    FIXTURE.write_text(text, encoding="utf-8")
    print(f"wrote {FIXTURE}")


if __name__ == "__main__":
    main()
