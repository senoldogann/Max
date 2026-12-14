"""Private, create-only publication of named browser recipes."""

import os
import re
import stat
import tempfile
from pathlib import Path

from maxd.browser.replay_recipe import ACTION_NAME, MAX_RECORD_BYTES, ReplayRecipe

_NAME = re.compile(ACTION_NAME)


class RecipeStore:
    """Recipes are local to the daemon, not editable files in the agent workspace."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, name: str) -> Path:
        if _NAME.fullmatch(name) is None:
            raise ValueError("invalid browser action name")
        return self.root / f"{name}.json"

    def load(self, name: str) -> ReplayRecipe | None:
        path = self._path(name)
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("browser action is not a private regular file")
            data = stream.read(MAX_RECORD_BYTES + 1)
        if len(data) > MAX_RECORD_BYTES:
            raise ValueError("browser action is too large")
        return ReplayRecipe.model_validate_json(data)

    def create(self, name: str, recipe: ReplayRecipe) -> bool:
        path = self._path(name)
        data = recipe.model_dump_json().encode()
        if len(data) > MAX_RECORD_BYTES:
            raise ValueError("browser action is too large")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, temp = tempfile.mkstemp(dir=self.root, prefix=".action-", suffix=".tmp")
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temp, path, follow_symlinks=False)
            except FileExistsError:
                return False
            return True
        finally:
            Path(temp).unlink(missing_ok=True)
