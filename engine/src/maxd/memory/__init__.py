"""The owner's SOUL.md and MEMORY.md, seeded from defaults/ and read per run."""

from maxd.memory.files import (
    DEFAULT_TEMPLATES_DIR,
    MEMORY_BUDGET_BYTES,
    MemoryContents,
    MemoryFile,
    MemoryFiles,
    append_bullet_line,
    normalize_trailing_newline,
)

__all__ = [
    "DEFAULT_TEMPLATES_DIR",
    "MEMORY_BUDGET_BYTES",
    "MemoryContents",
    "MemoryFile",
    "MemoryFiles",
    "append_bullet_line",
    "normalize_trailing_newline",
]
