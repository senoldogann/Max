"""The Mac app's own device token, kept in a 0600 file next to the store.

The Mac app talks to maxd over loopback with a device token like any other client (loopback
is not exempt). maxd makes sure a valid token for the local app exists at startup and writes
its plaintext to ``<data_dir>/local-device-token`` with mode 0600, so only the owner's user
can read it. A file whose token no longer verifies (revoked, or a fresh store) is replaced.
"""

import os
import subprocess
import tempfile
from pathlib import Path

from maxd.store.device_status import is_active
from maxd.store.tokens import DeviceTokenStore

LOCAL_TOKEN_FILE_NAME = "local-device-token"
# The name a fresh local row starts with; startup replaces it with the Mac's
# ComputerName (see computer_name) unless the owner renamed the device.
LOCAL_DEVICE_NAME = "mac-app"


def _read_token(path: Path) -> str | None:
    if not path.is_file():
        return None
    token = path.read_text(encoding="utf-8").strip()
    return token or None


def _write_private(path: Path, text: str) -> None:
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        os.fchmod(handle, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def ensure_local_token(store: DeviceTokenStore, data_dir: Path) -> Path:
    """Make sure ``<data_dir>/local-device-token`` holds a token that verifies; return the
    file's path. Creates a new ``mac-app`` device token only when the file is missing or its
    token no longer verifies. Other active local credentials are retired on startup."""
    path = data_dir / LOCAL_TOKEN_FILE_NAME
    existing = _read_token(path)
    current = store.lookup(existing) if existing else None
    if (
        current is not None
        and current.kind == "local"
        and is_active(current.pending_until, current.revoked_at)
    ):
        store.revoke_other_locals(current.id)
        path.chmod(0o600)
        return path
    _write_private(path, store.replace_local_token(LOCAL_DEVICE_NAME) + "\n")
    return path


def computer_name() -> str:
    """This Mac's ComputerName, as the owner set it in System Settings.

    The one source for the local device's display name; there is no fallback
    chain. Raises a clear error when it cannot be read, so startup fails
    loudly instead of showing a made-up name.
    """
    try:
        result = subprocess.run(
            ["/usr/sbin/scutil", "--get", "ComputerName"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except OSError as error:
        raise RuntimeError(f"Could not read this Mac's ComputerName: {error}") from error
    name = result.stdout.strip()
    if result.returncode != 0 or not name:
        raise RuntimeError(
            "Could not read this Mac's ComputerName: "
            f"scutil exited {result.returncode}: {result.stderr.strip()}"
        )
    return name
