"""The owner's IDENTITY.md, SOUL.md and MEMORY.md, seeded from defaults/ and read per run."""

from maxd.memory.files import (
    DEFAULT_TEMPLATES_DIR,
    IDENTITY_MAX_BYTES,
    MEMORY_BUDGET_BYTES,
    MemoryContents,
    MemoryFile,
    MemoryFiles,
    append_bullet_line,
    default_memory_text,
    normalize_trailing_newline,
)

__all__ = [
    "DEFAULT_TEMPLATES_DIR",
    "IDENTITY_MAX_BYTES",
    "MEMORY_BUDGET_BYTES",
    "MemoryContents",
    "MemoryFile",
    "MemoryFiles",
    "append_bullet_line",
    "default_memory_text",
    "normalize_trailing_newline",
]
