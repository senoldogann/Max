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
    identity_name,
    normalize_trailing_newline,
    with_identity_name,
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
    "identity_name",
    "normalize_trailing_newline",
    "with_identity_name",
]
