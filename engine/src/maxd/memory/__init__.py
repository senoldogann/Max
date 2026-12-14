"""SOUL.md, MEMORY.md and LESSONS.md, seeded from defaults/ and read per run."""

from maxd.memory.files import (
    DEFAULT_TEMPLATES_DIR,
    LESSONS_BUDGET_BYTES,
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
    "LESSONS_BUDGET_BYTES",
    "MEMORY_BUDGET_BYTES",
    "MemoryContents",
    "MemoryFile",
    "MemoryFiles",
    "append_bullet_line",
    "default_memory_text",
    "normalize_trailing_newline",
]
