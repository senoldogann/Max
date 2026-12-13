"""The engine build id that Max.app writes into the bundled engine source.

``apps/scripts/bundle_engine.sh`` hashes the bundled engine tree and writes the
result to ``build-id`` inside this package, so an installed engine can say
exactly which source it runs. A development checkout has no such file.
"""

import re
from pathlib import Path

ENGINE_BUILD_FILE = Path(__file__).resolve().parent / "build-id"
_BUILD_ID = re.compile(r"[0-9a-f]{64}")


class InvalidEngineBuild(ValueError):
    """The build-id file exists but does not hold one lowercase SHA-256 hex digest."""


def read_engine_build(path: Path) -> str | None:
    """Return the build id in ``path``, or ``None`` when the file does not exist."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        # Bytes that are not UTF-8 are a damaged file, not a traceback at the
        # caller: the manifest then says ``<other>`` and both commands exit 0.
        raise InvalidEngineBuild(f"{path} is not UTF-8 text") from None
    build = text.strip()
    if not _BUILD_ID.fullmatch(build):
        raise InvalidEngineBuild(f"{path} must hold a 64-character lowercase hex build id")
    return build
