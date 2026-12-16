"""Adapter that seeds the Max Chrome profile with the owner's sign-ins.

The owner's Chrome profile cannot be driven itself (Chrome locks a profile
while it runs), so its cookie files are copied into Max's profile while the
owner's Chrome is quit. Seeding stays cookies-only (docs/vault.md (c)):
local storage, passwords and card data stay behind. Max's profile is
marked as written with the system keychain (see ``profile/keychain.py``):
the copies stay encrypted with the real macOS Keychain key they were
written with, and nothing is decrypted or read. Cookie contents are never logged; the report carries
file names and byte sizes only.

Ported from Dot's ``browser/chrome_import.py`` (c72dfdb3e) without its
local storage copy (PR #418 review, item 7): the copy is staged beside the
profile and swapped in all or nothing, and the staging folder never stays
behind unreported.
"""

import contextlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from maxd.browser.profile.errors import (
    CookieImportError,
    CookiesNotFoundError,
    CookiesTooLargeError,
    ImportStagingLeftError,
    InvalidSourceProfileError,
)
from maxd.browser.profile.holder import (
    refuse_while_chrome_runs,
    refuse_while_max_profile_held,
)
from maxd.browser.profile.keychain import marker_path, write_keychain_mode
from maxd.browser.profile.layout import (
    COOKIE_FILE_NAMES,
    COOKIES_NAME,
    MaxProfileLayout,
    cookie_files_to_copy,
    layout_for_user_data_dir,
    minimal_local_state,
)
from maxd.browser.profile.preferences import keep_session_cookies

_STAGING_NAME, _ASIDE_NAME, _REPLACED_NAME = ".max-import-staging", "previous", "replaced"

#: The most one copied cookie file may weigh. A real Chrome cookie store
#: and its SQLite sidecars are a few megabytes, so 64 MiB leaves generous
#: headroom for a heavy profile while refusing a corrupt or planted file
#: before it can fill Max's profile and the disk (PR #418 review).
MAX_COOKIE_FILE_BYTES = 64 * 1024 * 1024
_COPY_CHUNK_BYTES = 64 * 1024


@dataclass(frozen=True, slots=True)
class CopiedFile:
    """One copied cookie file and its size in bytes."""

    name: str
    byte_size: int


@dataclass(frozen=True, slots=True)
class ImportReport:
    """What a sign-in import copied, and where it landed.

    ``staging_left`` names a staging folder that could not be removed
    after a made import: what the profile held before, to delete by hand.
    """

    source_profile: str
    destination_profile_dir: Path
    copied: tuple[CopiedFile, ...]
    local_state_written: bool
    staging_left: str | None = None


def validate_source_profile(source_profile: str) -> str:
    """``source_profile`` when it is one plain path component, else refuse.

    Anything with a separator or a dot component could point the copy
    outside the owner's Chrome data directory.
    """
    if (
        not source_profile
        or source_profile in {".", ".."}
        or "/" in source_profile
        or "\\" in source_profile
        or "\x00" in source_profile
    ):
        raise InvalidSourceProfileError(f"{source_profile!r} is not a Chrome profile name")
    return source_profile


def ensure_max_profile(max_user_data_dir: Path) -> tuple[MaxProfileLayout, bool]:
    """Create the Max profile layout, writing a minimal ``Local State``
    when there is none. Returns the layout and whether it was written."""
    layout = layout_for_user_data_dir(max_user_data_dir)
    layout.profile_dir.mkdir(parents=True, exist_ok=True)
    if layout.local_state_path.exists():
        return layout, False
    layout.local_state_path.write_text(minimal_local_state(), encoding="utf-8")
    return layout, True


def _refuse_oversized(source_profile_dir: Path, names: tuple[str, ...]) -> None:
    """Refuse before copying when a cookie file is over the size cap.

    Checked for every file up front, so an oversized sidecar refuses
    the import before the good files are staged either.
    """
    for name in names:
        byte_size = (source_profile_dir / name).stat().st_size
        if byte_size > MAX_COOKIE_FILE_BYTES:
            raise CookiesTooLargeError(
                f"Chrome's {name} file is {byte_size} bytes, over the "
                f"{MAX_COOKIE_FILE_BYTES} byte limit for importing sign-ins; "
                "it was not copied"
            )


def _copy_atomically(source: Path, destination: Path) -> int:
    """Copy one file via a temp file in the destination dir plus rename.

    The copy counts as it goes and stops at the size cap: a file that
    grows after the up-front check, or a link to a device that never
    ends, must not fill the disk either.
    """
    handle, temp_name = tempfile.mkstemp(
        dir=destination.parent, prefix=f".{destination.name}.", suffix=".tmp"
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(handle, "wb") as temp_file, source.open("rb") as source_file:
            copied = 0
            while chunk := source_file.read(_COPY_CHUNK_BYTES):
                copied += len(chunk)
                if copied > MAX_COOKIE_FILE_BYTES:
                    raise CookiesTooLargeError(
                        f"Chrome's {source.name} file grew past the "
                        f"{MAX_COOKIE_FILE_BYTES} byte limit for importing "
                        "sign-ins while it was copied; it was not copied"
                    )
                temp_file.write(chunk)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        temp_path.chmod(0o600)
        byte_size = temp_path.stat().st_size
        os.replace(temp_path, destination)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            temp_path.unlink()
        raise
    return byte_size


def _discard(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _put_back(held: list[tuple[Path, Path]], put_in: list[Path]) -> list[Path]:
    """Undo a failed swap; the paths that could not be put right."""
    stranded: list[Path] = []
    for path in put_in:
        try:
            _discard(path)
        except OSError:
            stranded.append(path)
    for aside, original in held:
        try:
            os.replace(aside, original)
        except OSError:
            stranded.append(aside)
    return stranded


def _remove_staging(staging: Path) -> Path | None:
    """Remove the staging folder; the folder when it could not be removed."""
    try:
        shutil.rmtree(staging)
    except FileNotFoundError:
        return None
    except OSError:
        return staging
    return None


def _swap_in(staging: Path, layout: MaxProfileLayout) -> Path | None:
    """Move the staged sign-ins into the profile, all or nothing.

    What the profile held goes aside first and comes back when a step
    fails: cookies under a marker naming the wrong key are cookies
    Chrome cannot decrypt, and it deletes them as it starts. Returns
    the staging folder when it could not be removed after a made import.
    """
    aside = staging / _ASIDE_NAME
    aside.mkdir(parents=True, exist_ok=True)
    steps = [(staging / name, layout.profile_dir / name) for name in COOKIE_FILE_NAMES]
    marker = marker_path(layout.user_data_dir)
    held: list[tuple[Path, Path]] = []
    put_in: list[Path] = []
    try:
        for staged, destination in steps:
            if destination.exists() or destination.is_symlink():
                os.replace(destination, aside / destination.name)
                held.append((aside / destination.name, destination))
            if staged.exists():
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged, destination)
                put_in.append(destination)
        if marker.exists():
            os.replace(marker, aside / marker.name)
            held.append((aside / marker.name, marker))
        write_keychain_mode(layout.user_data_dir, "system")
        put_in.append(marker)
        # Last, so a failed import leaves the preferences as they were:
        # imported session cookies are deleted by Chrome's first start
        # on them unless the last run is said to have crashed.
        keep_session_cookies(layout.user_data_dir, create=True)
    except BaseException as error:
        stranded = _put_back(held, put_in)
        if stranded and isinstance(error, Exception):
            raise CookieImportError(
                "the import failed and could not put the profile back as it was; "
                f"the files that are not back are kept in {staging} and the new "
                "ones named here are still in the profile: "
                + ", ".join(str(path) for path in stranded)
            ) from error
        if not stranded:
            _remove_staging(staging)
        raise
    # Renamed first, so ``previous`` only ever means a failed import's.
    try:
        os.replace(aside, staging / _REPLACED_NAME)
    except OSError:
        return aside
    left = _remove_staging(staging / _REPLACED_NAME)
    return left if left is not None else _remove_staging(staging)


def _prepare_staging(max_user_data_dir: Path) -> Path:
    staging = max_user_data_dir / _STAGING_NAME
    aside = staging / _ASIDE_NAME
    if aside.is_dir() and any(aside.iterdir()):
        raise ImportStagingLeftError(
            "an earlier import left files of this profile in its staging "
            f"folder {staging}: if that import failed and could not put the "
            "profile back, move them back by hand; if it was made, they are "
            "what the profile held before it and the folder can be deleted; "
            "then import again"
        )
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    staging.chmod(0o700)
    return staging


def import_cookies(
    source_user_data_dir: Path,
    source_profile: str,
    max_user_data_dir: Path,
) -> ImportReport:
    """Copy ``source_profile``'s sign-ins into the Max profile.

    Copies the cookie files (with SQLite sidecars) and nothing else —
    never ``Local Storage`` (docs/vault.md (c)) — and marks Max's profile
    ``system``. Refuses while Chrome holds the source profile or a Chrome
    holds Max's, when there is no ``Cookies`` file, and before copying
    anything when a cookie file is over ``MAX_COOKIE_FILE_BYTES``. A
    re-import replaces the previous cookies, dropping stale sidecars.
    """
    validate_source_profile(source_profile)
    if source_user_data_dir.resolve() == max_user_data_dir.resolve():
        raise InvalidSourceProfileError("the source is Max's own browser profile")
    refuse_while_chrome_runs(source_user_data_dir)
    refuse_while_max_profile_held(max_user_data_dir)
    source_profile_dir = source_user_data_dir / source_profile
    available: set[str] = (
        {entry.name for entry in source_profile_dir.iterdir()}
        if source_profile_dir.is_dir()
        else set()
    )
    names = cookie_files_to_copy(available)
    if COOKIES_NAME not in names:
        raise CookiesNotFoundError(f"no Cookies file in source profile {source_profile!r}")
    _refuse_oversized(source_profile_dir, names)
    layout, local_state_written = ensure_max_profile(max_user_data_dir)
    staging = _prepare_staging(max_user_data_dir)
    try:
        copied = tuple(
            CopiedFile(
                name=name,
                byte_size=_copy_atomically(source_profile_dir / name, staging / name),
            )
            for name in names
        )
    except BaseException:
        _remove_staging(staging)
        raise
    left = _swap_in(staging, layout)
    return ImportReport(
        source_profile=source_profile,
        destination_profile_dir=layout.profile_dir,
        copied=copied,
        local_state_written=local_state_written,
        staging_left=None if left is None else str(left),
    )
