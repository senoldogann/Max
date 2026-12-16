"""Keeping a run's finished downloads on disk (task 746).

Split out of ``files`` so each module stays under the line limit; the
methods are ``RunFiles``' own, mixed in. The host provides ``_naming``
and ``downloads_dir``.
"""

import asyncio
import os
from contextlib import suppress
from pathlib import Path

from playwright.async_api import Download
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.files_logic import unique_name


class RunDownloads:
    """The download-keeping half of ``RunFiles`` (see ``files``)."""

    _naming: asyncio.Lock

    def downloads_dir(self, run_id: str) -> Path:
        raise NotImplementedError

    async def _keep(self, run_id: str, download: Download, name: str) -> tuple[str, int, int]:
        """Copy the download into the run's folder; return its name and
        (device, inode), stated under the naming lock (task 398).

        The kept name is claimed by creating the file exclusively
        before the copy, retrying on the next name when a collision
        wins the race, so the copy can only ever overwrite this
        claim, never a file already kept (task 746). A failed copy
        removes the partial file and propagates as ``OSError``, so
        the caller reports one save error and nothing is kept.
        """
        folder = self.downloads_dir(run_id)
        async with self._naming:
            folder.mkdir(parents=True, exist_ok=True)
            taken = {path.name for path in folder.iterdir()}
            while True:
                final = unique_name(name, frozenset(taken))
                path = folder / final
                try:
                    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666))
                except FileExistsError:
                    taken.add(final)
                    continue
                break
            claimed = path.stat()
            try:
                await download.save_as(path)
                info = path.stat()
            except asyncio.CancelledError:
                self._remove_claim(path, claimed.st_dev, claimed.st_ino)
                raise
            except PlaywrightError as error:
                self._remove_claim(path, claimed.st_dev, claimed.st_ino)
                raise OSError(f"could not save the download: {error}") from error
            except OSError:
                self._remove_claim(path, claimed.st_dev, claimed.st_ino)
                raise
        return final, info.st_dev, info.st_ino

    @staticmethod
    def _remove_claim(path: Path, device: int, inode: int) -> None:
        """Remove a failed copy's partial file, only while it is still
        the very file this save claimed."""
        with suppress(OSError):
            info = path.stat()
            if (info.st_dev, info.st_ino) == (device, inode):
                path.unlink()
