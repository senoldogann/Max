"""Write Max's prompt surface (system prompts and tool schemas) to its checked-in files.

Usage, from ``engine/``: ``uv run python scripts/generate_prompt_surface.py``.
``tests/evals/test_prompt_surface.py`` fails until the files match the code.
"""

import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
# The harness lives with the tests, which pytest puts on the path the same way.
sys.path.insert(0, str(ENGINE / "tests"))

from support.evals.surface import (  # noqa: E402
    SURFACE_CEILING_CHARS,
    SURFACE_DIR,
    current_surface_files,
    prompt_parts,
    sent_characters,
    served_tools,
    write_surface,
)


def main() -> None:
    """Render the surface and write it; refuse a rendering over the ceiling."""
    sent = sent_characters(prompt_parts(), served_tools())
    if sent > SURFACE_CEILING_CHARS:
        raise SystemExit(
            f"one run sends {sent} characters of prompt and tools, over the ceiling "
            f"of {SURFACE_CEILING_CHARS}; shorten a prompt or tool description, or add "
            "a file under engine/surface-budget/ in a PR that says why; nothing was written"
        )
    files = current_surface_files()
    write_surface(ENGINE / SURFACE_DIR, files)
    print(f"wrote {len(files)} files to {ENGINE / SURFACE_DIR} ({sent} characters sent)")


if __name__ == "__main__":
    main()
