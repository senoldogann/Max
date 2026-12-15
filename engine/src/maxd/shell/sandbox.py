"""The macOS sandbox profile a shell command runs under (task 321).

Pure builder, adapted from Dot's profile builder (github.com/senoldogann/
Dot at f220a1e, ``policy/sandbox.py``) to ``docs/architecture/hands.md``.
The classification labels the approval card; this profile is the
boundary a script the classification cannot read still meets. It allows
everything but:

- reading or writing Max's data dir, ``/Applications/Max.app``,
  ``~/Library/LaunchAgents`` and ``~/Library/Keychains``;
- reading or writing the private key files in ``~/.ssh``, in its
  subdirectories and through symlinks (the agent socket stays open, so
  ``git`` over SSH still works), writing ``~/.ssh/authorized_keys`` or
  ``~/.ssh/config``, and reading or writing ``~/.aws``, ``~/.netrc``,
  ``~/.npmrc``, ``~/.config/gh`` and ``~/.gnupg`` (review-424), plus
  ``~/.docker``, ``~/.kube``, ``~/.git-credentials``, ``~/.config/op``,
  ``~/.config/gcloud``, ``~/.pypirc`` and ``~/.cargo/credentials.toml``
  (task 589), plus ``~/.codex/auth.json``, ``~/.vault-token``,
  ``~/.pgpass``, ``~/.config/github-copilot``,
  ``~/.terraform.d/credentials.tfrc.json``, ``~/.azure``,
  ``~/.gem/credentials``, ``~/.config/hub``, ``~/.yarnrc.yml`` and
  ``~/.m2/settings.xml`` (review-531-r1; best-effort: shell histories
  and per-project ``.env`` files cannot be sealed outright);
- reading or writing browser profiles and the Mail and Messages stores;
- having another program act outside the sandbox: Launch Services
  (``lsopen`` and its mach services), the pasteboard, launchd jobs
  (``job-creation`` and the programs that hand launchd, Shortcuts or
  Launch Services something to run);
- executing ``/usr/bin/security`` (the Keychain CLI);
- renaming or removing a folder above any sealed path, which would move
  it away from the path the profile names;
- when the conversation is tainted (task 319), the network at all:
  ``(deny network*)``, which also closes DNS exfiltration and, with it,
  the SSH agent socket for that command.

Paths must be resolved (realpath) by the caller: the sandbox matches
the path a file has, not the link a process names it by. Apple Events
cannot be denied by a profile (measured in Dot on macOS 26); the gate's
``osascript`` rule and the Automation grant stand in their way.
"""

from collections.abc import Sequence
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"

#: Files in ~/.ssh that are not private keys.
_SSH_PUBLIC_NAMES = frozenset({"config", "authorized_keys", "environment", "rc"})


def ssh_private_keys(home: Path) -> tuple[Path, ...]:
    """The private key files under ``~/.ssh``, resolved.

    Subdirectories and symlinks are followed (review-424): a key in
    ``~/.ssh/work/`` or reached through a link seals at its resolved
    path, which is the path the sandbox matches. Public keys, the
    config and the agent socket stay open; everything else regular is
    treated as a key. Blocking; the caller runs it in a thread.
    """
    keys: set[Path] = set()
    visited: set[Path] = set()
    stack = [home / ".ssh"]
    while stack:
        folder = stack.pop()
        try:
            resolved = folder.resolve()
            if resolved in visited:
                continue
            visited.add(resolved)
            entries = sorted(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name.endswith(".pub") or name in _SSH_PUBLIC_NAMES or name.startswith("known_hosts"):
                continue
            try:
                if entry.is_dir():
                    stack.append(entry)
                elif entry.is_file():
                    keys.add(entry.resolve())
            except OSError:
                continue
    return tuple(sorted(keys))


#: Programs that hand another program something to run outside the
#: sandbox, plus the Keychain CLI hands.md names.
_DENIED_EXEC: tuple[Path, ...] = (
    Path("/usr/bin/security"),
    Path("/bin/launchctl"),
    Path("/usr/bin/shortcuts"),
    Path(
        "/System/Library/Frameworks/CoreServices.framework/Versions/A/Frameworks/"
        "LaunchServices.framework/Versions/A/Support/lsregister"
    ),
)

#: Mach services a command may not look up: Launch Services (opening an
#: app or registering a bundle), the Shortcuts service (a shortcut's
#: "Run Shell Script" runs outside the sandbox) and the pasteboard
#: (what the owner just copied may be a password).
_DENIED_MACH: tuple[str, ...] = (
    "com.apple.coreservices.launchservicesd",
    "com.apple.launchservicesd",
    "com.apple.lsd.modifydb",
    "com.apple.lsd.mapdb",
    "com.apple.siri.VoiceShortcuts.xpc",
    "com.apple.pasteboard.1",
)

#: Stores under ``~/Library`` no shell command has any use for: browser
#: profiles (cookies and sign-ins) and the Mail and Messages stores.
_SEALED_LIBRARY: tuple[str, ...] = (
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


#: Credential stores under home no shell command has any use for
#: (review-424): cloud, netrc, npm, GitHub CLI and GnuPG credentials,
#: sealed like the keychains directory; then Docker and Kubernetes
#: configs, git's plain-text credential store, the 1Password CLI,
#: gcloud, PyPI and Cargo registry tokens (task 589); then OpenAI Codex,
#: GitHub Copilot, Terraform, Azure, Vault, Postgres, RubyGems, Hub,
#: Yarn and Maven credentials (review-531-r1); then OpenCode, configstore
#: (npm tools), Cloudflare Wrangler, rclone and s3cmd (review-531-r2). Best-effort: shell
#: histories and per-project ``.env`` files cannot be sealed outright.
_SEALED_HOME: tuple[str, ...] = (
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


def sealed_paths(home: Path, data_dir: Path) -> tuple[Path, ...]:
    """Every path the profile seals outright, from the resolved home and
    data dir. The ``~/.ssh`` private keys are named separately by the
    caller, which lists the folder.

    Each path appears as named and as resolved (review-424): a sealed
    folder that is a symlink seals its target, and the folder check a
    command's cwd goes through compares against both forms. Resolving
    a path that does not exist yet answers the path itself.
    """
    library = home / "Library"
    named = (
        data_dir,
        Path("/Applications/Max.app"),
        library / "LaunchAgents",
        library / "Keychains",
        *(home / store for store in _SEALED_HOME),
        *(library / store for store in _SEALED_LIBRARY),
    )
    sealed: list[Path] = []
    for path in named:
        for form in (path, path.resolve()):
            if form not in sealed:
                sealed.append(form)
    return tuple(sealed)


def _quoted(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _filters(kind: str, names: Sequence[str | Path]) -> str:
    return " ".join(f"({kind} {_quoted(str(name))})" for name in names)


def sandbox_profile(
    home: Path,
    data_dir: Path,
    ssh_private_keys: tuple[Path, ...],
    tainted: bool,
) -> str:
    """The profile text for one command. ``home`` and ``data_dir`` are
    resolved paths; ``ssh_private_keys`` are the resolved private key
    files under ``~/.ssh``; ``tainted`` adds ``(deny network*)``."""
    sealed = sealed_paths(home, data_dir)
    ssh = home / ".ssh"
    ancestors = sorted(
        {
            folder
            for path in (*sealed, *ssh_private_keys)
            for folder in path.parents
            if folder != Path(folder.anchor)
        }
    )
    rules = [
        "(version 1)",
        "(allow default)",
        f"(deny file-read* file-write* {_filters('subpath', sorted(set(sealed)))})",
    ]
    if ssh_private_keys:
        rules.append(
            f"(deny file-read* file-write* {_filters('literal', sorted(set(ssh_private_keys)))})"
        )
    ssh_write_denied = sorted(
        {
            form
            for name in ("authorized_keys", "config")
            for form in (ssh / name, (ssh / name).resolve())
        }
    )
    rules.append(f"(deny file-write* {_filters('literal', ssh_write_denied)})")
    if ancestors:
        rules.append(f"(deny file-write* {_filters('literal', ancestors)})")
    rules.append("(deny lsopen)")
    rules.append(f"(deny process-exec {_filters('literal', list(_DENIED_EXEC))})")
    rules.append(f"(deny mach-lookup {_filters('global-name', list(_DENIED_MACH))})")
    rules.append("(deny job-creation)")
    if tainted:
        rules.append("(deny network*)")
    return "\n".join(rules)
