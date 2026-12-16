"""The places the file tools never read or change, beyond the data dir and the system.

One list, documented in docs/architecture/hands.md ("Refused places"):

- :data:`HOME_REFUSED`, relative to the owner's home: Max's own data and app
  copy, login items, keychains, the provider CLI's config (its hooks and
  standing instructions run inside maxd's process tree), and the sealed
  credential, browser, mail and message stores (:data:`SEALED_HOME` and
  :data:`SEALED_LIBRARY`), which the shell sandbox seals from the same
  lists, so neither boundary is narrower than the other.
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

#: Credential stores under home no tool has any use for (review-424,
#: task 589, review-531): cloud, netrc, npm, GitHub CLI and GnuPG, then
#: Docker and Kubernetes, git's plain-text store, the 1Password CLI,
#: gcloud, PyPI and Cargo tokens, then Codex, Copilot, Terraform, Azure,
#: Vault, Postgres, RubyGems, Hub, Yarn and Maven, then OpenCode,
#: configstore, Wrangler, rclone and s3cmd. The shell sandbox seals the
#: same list (``maxd.shell.sandbox`` imports it): one list, so the file
#: tools never refuse fewer places than the sandbox seals (task 322
#: security review). Best-effort: shell histories and per-project
#: ``.env`` files cannot be sealed outright.
SEALED_HOME: tuple[str, ...] = (
    ".aws",
    ".netrc",
    ".npmrc",
    ".config/gh",
    ".gnupg",
    ".docker",
    ".kube",
    ".git-credentials",
    ".config/op",
    ".config/gcloud",
    ".pypirc",
    ".cargo/credentials.toml",
    ".cargo/credentials",
    ".codex/auth.json",
    ".vault-token",
    ".pgpass",
    ".config/github-copilot",
    ".terraform.d/credentials.tfrc.json",
    ".azure",
    ".gem/credentials",
    ".config/hub",
    ".yarnrc.yml",
    ".m2/settings.xml",
    ".local/share/opencode/auth.json",
    ".config/configstore",
    ".wrangler",
    ".config/.wrangler",
    "Library/Preferences/.wrangler",
    ".config/rclone",
    ".s3cfg",
)

#: Stores under ``~/Library`` no tool has any use for: browser profiles
#: (cookies and sign-ins) and the Mail and Messages stores, containers
#: included. Shared with the shell sandbox like :data:`SEALED_HOME`.
SEALED_LIBRARY: tuple[str, ...] = (
    "Application Support/Google/Chrome",
    "Application Support/Chromium",
    "Application Support/BraveSoftware",
    "Application Support/Microsoft Edge",
    "Application Support/Arc",
    "Application Support/Vivaldi",
    "Application Support/Opera",
    "Application Support/Firefox",
    "Safari",
    "Containers/com.apple.Safari",
    "Mail",
    "Containers/com.apple.mail",
    "Group Containers/group.com.apple.mail",
    "Messages",
    "Containers/com.apple.MobileSMS",
    "Group Containers/group.com.apple.messages",
)

#: Relative to the owner's home. Each one is refused with everything
#: inside it: the sealed stores above, plus what only the file tools
#: refuse (Max itself, login items, keychains, the provider CLI's
#: config, the Chrome prerelease channels, Safari's app-support folder
#: and the shared cookie jar).
HOME_REFUSED: tuple[str, ...] = (
    # Max itself: the default data dir (refused even when MAX_DATA_DIR
    # points elsewhere, since MaxAgent always runs maxd from here) and
    # a user copy.
    "Library/Application Support/Max",
    "Applications/Max.app",
    # Login items and the keychains.
    "Library/LaunchAgents",
    "Library/Keychains",
    # The provider CLI's config: settings hooks, CLAUDE.md, agents, skills.
    ".claude",
    ".claude.json",
    # Browser data the sandbox list does not name.
    "Library/Application Support/Google/Chrome Beta",
    "Library/Application Support/Google/Chrome Canary",
    "Library/Application Support/Safari",
    "Library/Cookies",
    *SEALED_HOME,
    *(f"Library/{store}" for store in SEALED_LIBRARY),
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
