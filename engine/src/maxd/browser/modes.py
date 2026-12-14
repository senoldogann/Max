"""Which Chrome the browser tools work in, and where that choice lives.

Two modes (task 554, ported from Dot's ``browser/modes.py`` at c72dfdb3e):
``own`` is Max's own Chrome on Max's profile (the default), ``owner`` is the
Chrome the owner already has open, attached over ``DevToolsActivePort``.
The choice is a file in the data directory, so it survives a restart; the
running service switches pools in place, so changing it needs no restart.
"""

import json
import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

logger = logging.getLogger(__name__)

type BrowserMode = Literal["own", "owner"]

MODE_OWN: BrowserMode = "own"
MODE_OWNER: BrowserMode = "owner"
BROWSER_MODES: tuple[BrowserMode, ...] = (MODE_OWN, MODE_OWNER)
DEFAULT_MODE: BrowserMode = MODE_OWN

MODE_FILE_NAME = "browser-mode.json"


def parse_mode(value: object) -> BrowserMode | None:
    """The mode ``value`` names, or ``None`` when it names none."""
    if value == MODE_OWN:
        return MODE_OWN
    if value == MODE_OWNER:
        return MODE_OWNER
    return None


def default_owner_chrome_dir(home: Path) -> Path:
    """The user data directory of the owner's Google Chrome on macOS."""
    return home / "Library" / "Application Support" / "Google" / "Chrome"


@dataclass(frozen=True, slots=True)
class ModeStore:
    """The persisted browser mode: one small JSON file in the data directory."""

    path: Path

    @classmethod
    def in_data_dir(cls, data_dir: Path) -> "ModeStore":
        return cls(data_dir / MODE_FILE_NAME)

    def read(self) -> BrowserMode:
        """The saved mode; a missing or unreadable file means the default.

        A broken file never stops the engine: it is logged and the default
        (Max's own Chrome) is used, the same posture as the settings file.
        """
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return DEFAULT_MODE
        except OSError as error:
            logger.warning(
                "browser_mode_file_unreadable",
                extra={"path": str(self.path), "error": str(error)},
            )
            return DEFAULT_MODE
        try:
            data: object = json.loads(raw)
        except json.JSONDecodeError as error:
            logger.warning(
                "browser_mode_file_invalid",
                extra={"path": str(self.path), "error": str(error)},
            )
            return DEFAULT_MODE
        mode = (
            parse_mode(cast(dict[str, object], data).get("mode"))
            if isinstance(data, dict)
            else None
        )
        if mode is None:
            logger.warning("browser_mode_file_invalid", extra={"path": str(self.path)})
            return DEFAULT_MODE
        return mode

    def write(self, mode: BrowserMode) -> None:
        """Save ``mode`` atomically: a temp file beside it, fsync, rename."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp = tempfile.mkstemp(
            dir=self.path.parent, prefix=".browser-mode-", suffix=".tmp"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump({"mode": mode}, stream, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, self.path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
