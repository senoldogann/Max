"""The ``sandbox-exec`` profile a shell command starts in (task 321).

Ported from Dot's ``policy/sandbox.py`` (commit f220a1e), trimmed to Max.
The builder is pure; the adapter (:func:`sandbox_paths`) resolves the paths
it needs, since the sandbox matches the path a file has, not a link to it.

The profile allows everything but:

- reading or writing Max's data dir, ``/Applications/Max.app``, the
  Keychains, browser profiles and the Mail and Messages stores;
- writing what Max loads (the engine checkout) and ``~/Library/LaunchAgents``;
- renaming or removing any folder above those, which would move them away
  from the paths the profile names;
- reading the private keys in ``~/.ssh`` (``config``, ``known_hosts`` and
  the ``.pub`` files stay readable; the agent socket is a socket, which a
  file rule does not touch);
- having another program act outside it: Launch Services (``lsopen`` and
  its mach services), the pasteboard, launchd jobs, Shortcuts;
- running ``/usr/bin/security``, the Keychain's command line;
- signalling or reading process information of any process outside the
  command's own sandbox (``(target others)``): its own children stay
  reachable, maxd, the CLI and the owner's apps do not. ``ps`` cannot
  run inside the sandbox at all (it is set-uid). Measured on macOS 26:
  no rule here stops ``sysctl(KERN_PROCARGS2)``, so a program the command
  runs can still read another same-user process's arguments and
  environment; nothing secret may live in the environment of a process
  that outlives a command (docs/architecture/hands.md);
- in a tainted conversation, any network, DNS and background URL
  sessions included.

Apple Events are not covered (``appleevent-send`` rules hold nothing on
macOS 26, measured in Dot): ``osascript`` always asks instead, and the
spawn helper disclaims responsibility so a child never inherits
MaxAgent's Automation or Accessibility grants.
"""

from dataclasses import dataclass
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"

#: Programs that hand something to a process outside the sandbox, and the
#: Keychain's command line.
DENIED_PROGRAMS: tuple[str, ...] = (
    "/usr/bin/security",
    "/bin/launchctl",
    "/usr/bin/shortcuts",
    "/System/Library/Frameworks/CoreServices.framework/Versions/A/Frameworks/"
    "LaunchServices.framework/Versions/A/Support/lsregister",
)
#: Launch Services (open an app or a document by another process), the
#: pasteboard, and the Shortcuts service.
DENIED_SERVICES: tuple[str, ...] = (
    "com.apple.coreservices.launchservicesd",
    "com.apple.lsd.mapdb",
    "com.apple.lsd.modifydb",
    "com.apple.pasteboard.1",
    "com.apple.siri.VoiceShortcuts.xpc",
)
#: The DNS resolver's services and the background URL session daemon,
#: closed with the network when tainted.
DNS_SERVICES: tuple[str, ...] = (
    "com.apple.dnssd.service",
    "com.apple.mDNSResponder",
    "com.apple.nsurlsessiond",
)

#: Folders under home whose contents no command reads or writes.
HOME_SEALED: tuple[str, ...] = (
    "Library/Keychains",
    "Library/Mail",
    "Library/Messages",
    "Library/Safari",
    "Library/Cookies",
    "Library/Application Support/Google/Chrome",
    "Library/Application Support/Chromium",
    "Library/Application Support/BraveSoftware",
    "Library/Application Support/Microsoft Edge",
    "Library/Application Support/Arc",
    "Library/Application Support/Firefox",
    "Library/Containers/com.apple.Safari",
)
#: ``~/.ssh`` files a command may read: never a private key.
SSH_READABLE: tuple[str, ...] = ("config", "known_hosts")


@dataclass(frozen=True, slots=True)
class SandboxPaths:
    """Resolved paths the profile names."""

    #: Neither read nor written.
    sealed: tuple[Path, ...]
    #: Not written.
    unwritable: tuple[Path, ...]
    #: ``~/.ssh``, resolved.
    ssh_dir: Path
    #: The ``~/.ssh`` files a command may read: config, known_hosts, ``*.pub``.
    ssh_readable: tuple[Path, ...]


def _quoted(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _filters(kind: str, names: tuple[str, ...]) -> str:
    return " ".join(f"({kind} {_quoted(name)})" for name in names)


def _strings(paths: tuple[Path, ...]) -> tuple[str, ...]:
    return tuple(sorted({str(path) for path in paths}))


def _ancestors(paths: tuple[Path, ...]) -> tuple[Path, ...]:
    return tuple(
        folder for path in paths for folder in path.parents if folder != Path(folder.anchor)
    )


def _file_rules(paths: SandboxPaths) -> list[str]:
    rules: list[str] = []
    if paths.sealed:
        rules.append(f"(deny file-read* file-write* {_filters('subpath', _strings(paths.sealed))})")
    if paths.unwritable:
        rules.append(f"(deny file-write* {_filters('subpath', _strings(paths.unwritable))})")
    named = (*paths.sealed, *paths.unwritable, paths.ssh_dir)
    rules.append(f"(deny file-write* {_filters('literal', _strings(_ancestors(named)))})")
    ssh = str(paths.ssh_dir)
    rules.append(f"(deny file-read* file-write* {_filters('subpath', (ssh,))})")
    rules.append(f"(allow file-read-metadata {_filters('literal', (ssh,))})")
    if paths.ssh_readable:
        rules.append(f"(allow file-read* {_filters('literal', _strings(paths.ssh_readable))})")
    return rules


def sandbox_profile(paths: SandboxPaths, tainted: bool) -> str:
    """The profile for one command; ``tainted`` closes the network and DNS."""
    rules = ["(version 1)", "(allow default)", *_file_rules(paths)]
    rules.append("(deny lsopen)")
    rules.append(f"(deny mach-lookup {_filters('global-name', DENIED_SERVICES)})")
    rules.append("(deny job-creation)")
    rules.append(f"(deny process-exec {_filters('literal', DENIED_PROGRAMS)})")
    rules.append("(deny signal (target others))")
    rules.append("(deny process-info* (target others))")
    if tainted:
        rules.append("(deny network*)")
        rules.append(f"(deny mach-lookup {_filters('global-name', DNS_SERVICES)})")
    return "\n".join(rules)


def confinement(helper: Path, profile: str) -> tuple[str, ...]:
    """The words that start a command: the spawn helper, then ``sandbox-exec``."""
    return (str(helper), SANDBOX_EXEC, "-p", profile)


def sandbox_paths(
    home: Path, data_dir: Path, app_bundle: Path, engine_code: Path | None
) -> SandboxPaths:
    """Resolve the profile's paths on this Mac. Blocking: it reads the file system."""
    sealed = (
        data_dir.resolve(),
        app_bundle.resolve(),
        *((home / relative).resolve() for relative in HOME_SEALED),
    )
    unwritable = (
        (home / "Library" / "LaunchAgents").resolve(),
        *((engine_code.resolve(),) if engine_code is not None else ()),
    )
    ssh_dir = (home / ".ssh").resolve()
    public = tuple(ssh_dir.glob("*.pub")) if ssh_dir.is_dir() else ()
    readable = tuple(ssh_dir / name for name in SSH_READABLE) + public
    return SandboxPaths(sealed, unwritable, ssh_dir, readable)
