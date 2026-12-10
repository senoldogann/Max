"""SOUL.md and MEMORY.md in the data dir: seeded from ``defaults/``, read per run.

The copies in the data dir are the source of truth and the owner may edit
them while maxd runs, so seeding never overwrites an existing file and
:meth:`MemoryFiles.read` goes back to disk on every run.
"""

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

MEMORY_BUDGET_BYTES = 16 * 1024

# engine/src/maxd/memory/files.py -> repo root, where defaults/ lives.
_DEFAULT_TEMPLATES_DIR = Path(__file__).resolve().parents[4] / "defaults"

_FILE_NAMES = ("SOUL.md", "MEMORY.md")


@dataclass(frozen=True, slots=True)
class MemoryContents:
    """The current text of the owner's SOUL.md and MEMORY.md."""

    soul: str
    memory: str


class MemoryFiles:
    """Adapter over the owner's SOUL.md and MEMORY.md in the data dir."""

    def __init__(self, data_dir: Path, templates_dir: Path | None = None) -> None:
        self._data_dir = data_dir
        self._templates_dir = _DEFAULT_TEMPLATES_DIR if templates_dir is None else templates_dir

    def ensure_seeded(self) -> None:
        """Copy each template into the data dir only when the file is missing.

        A missing template is a startup error naming its path; there is no
        fallback content. Existing files are the owner's and stay untouched.
        """
        for name in _FILE_NAMES:
            template = self._templates_dir / name
            if not template.is_file():
                raise FileNotFoundError(f"memory template is missing: {template}")
        self._data_dir.mkdir(parents=True, exist_ok=True)
        for name in _FILE_NAMES:
            target = self._data_dir / name
            if not target.exists():
                shutil.copyfile(self._templates_dir / name, target)

    def read(self) -> MemoryContents:
        """Read both files from disk, warning when MEMORY.md is over budget."""
        soul = (self._data_dir / "SOUL.md").read_text(encoding="utf-8")
        memory_path = self._data_dir / "MEMORY.md"
        memory_bytes = memory_path.read_bytes()
        if len(memory_bytes) > MEMORY_BUDGET_BYTES:
            logger.warning(
                "memory_file_over_budget",
                extra={
                    "path": str(memory_path),
                    "memory_bytes": len(memory_bytes),
                    "budget_bytes": MEMORY_BUDGET_BYTES,
                },
            )
        return MemoryContents(soul=soul, memory=memory_bytes.decode("utf-8"))
