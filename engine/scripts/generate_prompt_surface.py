"""Write Max's prompt surface (system prompts and tool schemas) to its checked-in file.

Usage, from ``engine/``: ``uv run python scripts/generate_prompt_surface.py``.
``tests/evals/test_prompt_surface.py`` fails until the file matches the code.
"""

import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
# The harness lives with the tests, which pytest puts on the path the same way.
sys.path.insert(0, str(ENGINE / "tests"))

from support.evals.surface import (  # noqa: E402
    SURFACE_CEILING_CHARS,
    SURFACE_FILE,
    current_surface,
)


def main() -> None:
    """Render the surface and write it; refuse a rendering over the ceiling."""
    rendered = current_surface()
    if len(rendered) > SURFACE_CEILING_CHARS:
        raise SystemExit(
            f"the prompt surface has {len(rendered)} characters, over the ceiling of "
            f"{SURFACE_CEILING_CHARS}; nothing was written"
        )
    path = ENGINE / SURFACE_FILE
    path.write_text(rendered, encoding="utf-8")
    print(f"wrote {path} ({len(rendered)} characters)")


if __name__ == "__main__":
    main()
