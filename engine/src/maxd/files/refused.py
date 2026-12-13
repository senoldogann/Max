"""The places the file tools never read or change, beyond the data dir and the system.

One list, documented in docs/architecture/hands.md ("Refused places"):

- :data:`HOME_REFUSED`, relative to the owner's home: Max's own data and app
  copy, login items, keychains, the provider CLI's config (its hooks and
  standing instructions run inside maxd's process tree), the common
  credential stores, and browser, mail and message data.
- :class:`ProtectedPaths`, found once at startup and passed in: the provider
  CLI binary and where it is installed, maxd's interpreter and its base
  Python, the engine's own code, and the running Max.app bundle.

Every ``Max.app`` bundle is refused by name wherever it sits
(:data:`APP_BUNDLE_NAME`). Nothing here reads the environment; ``main``
does that and passes the result in.
"""

import os
from dataclasses import dataclass
from pathlib import Path

#: Refused at any depth: a path with a part of this name (letter case aside).
APP_BUNDLE_NAME = "Max.app"

#: Relative to the owner's home. Each one is refused with everything inside it.
HOME_REFUSED: tuple[str, ...] = (
    # Max itself: the default data dir (refused even when MAX_DATA_DIR points
    # elsewhere, since MaxAgent always runs maxd from here) and a user copy.
    "Library/Application Support/Max",
    "Applications/Max.app",
    # Login items and the keychains.
    "Library/LaunchAgents",
    "Library/Keychains",
    # The provider CLI's config: settings hooks, CLAUDE.md, agents, skills.
    ".claude",
    ".claude.json",
    # Credential stores.
    ".config/gh",
    ".aws",
    ".netrc",
    ".npmrc",
    ".docker/config.json",
    ".gnupg",
    ".kube",
    # Browser profiles, cookies, mail and messages.
    "Library/Application Support/Google/Chrome",
    "Library/Application Support/Google/Chrome Beta",
    "Library/Application Support/Google/Chrome Canary",
    "Library/Application Support/Chromium",
    "Library/Application Support/Firefox",
    "Library/Application Support/Arc",
    "Library/Application Support/BraveSoftware",
    "Library/Application Support/Microsoft Edge",
    "Library/Application Support/Safari",
    "Library/Safari",
    "Library/Containers/com.apple.Safari",
    "Library/Cookies",
    "Library/Messages",
    "Library/Mail",
)


@dataclass(frozen=True, slots=True)
class ProtectedPaths:
    """Places Max's own running depends on, found at startup by ``main``.

    ``provider_cli`` is the CLI as configured; its link (if it is one), the
    file it resolves to and that file's folder are all refused, so a new
    version cannot be written in its place. ``interpreter`` holds
    ``sys.prefix``, ``sys.base_prefix`` and the folder of the resolved
    ``sys.executable``.
    """

    provider_cli: Path | None
    provider_config: Path | None
    interpreter: tuple[Path, ...]
    engine: Path
    app_bundle: Path | None


def home_refused(home: Path) -> tuple[Path, ...]:
    """:data:`HOME_REFUSED` under ``home``, not yet resolved."""
    return tuple(home / relative for relative in HOME_REFUSED)


def protected_roots(protected: ProtectedPaths) -> tuple[Path, ...]:
    """The places ``protected`` names, not yet resolved (``file_roots`` resolves them)."""
    found: list[Path] = [*protected.interpreter, protected.engine]
    if protected.provider_cli is not None:
        installed = Path(os.path.realpath(protected.provider_cli))
        found.extend((protected.provider_cli, installed, installed.parent))
    if protected.provider_config is not None:
        found.append(protected.provider_config)
    if protected.app_bundle is not None:
        found.append(protected.app_bundle)
    return tuple(found)


def names_app_bundle(path: Path) -> bool:
    """Whether a part of ``path`` is a ``Max.app`` bundle, letter case aside."""
    wanted = APP_BUNDLE_NAME.casefold()
    return any(part.casefold() == wanted for part in path.parts)
