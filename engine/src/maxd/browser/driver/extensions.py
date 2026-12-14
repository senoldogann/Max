"""Load, list and remove unpacked Chrome extensions in Max's own Chrome (task 560).

Ported from Dot's ``src/dotagent/browser/extensions.py`` at ``c72dfdb3e``. Dot
loads the extension over the pipe Playwright started Chrome with; Max does the
same through a browser-level DevTools Protocol session
(``Browser.new_browser_cdp_session``), which is where the ``Extensions`` domain
lives. Measured on branded Chrome (Dot, 158): the call needs no further switch,
the extension's MV3 service worker runs, and the extension is gone when Chrome
next starts.

So Max keeps what a run loaded in the profile (``max-extensions.json``) and
loads it again each time it starts Chrome on that profile, until a run removes
it. Chrome loads a copy Max made of the folder (``max-extensions/`` in the
profile), which a run's commands may neither read nor change: the code that
runs at the next start is the code that was approved, not whatever the folder
holds by then. Max's own Chrome only: in owner mode the extension tools
refuse (task 554), so nothing loads into the owner's Chrome.

Dot's ``payment_guard.py`` has no counterpart here: Max has no page-script tool
such as ``browser_eval``, so a page's own click never reaches Max's code.
"""

import asyncio
import logging
import os
import secrets
import shutil
import stat
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.extension_rules import (
    LEFT_OUT,
    ExtensionRefusedError,
    LoadedExtension,
    TreeFacts,
    copy_folder_name,
    find_record,
    folder_refusal,
    loaded_from,
    manifest_refusal,
    records_from_json,
    records_json,
    with_loaded,
    without,
)
from maxd.browser.driver.types import BrowserDriverError

_LOG = logging.getLogger(__name__)

#: The record of the extensions Max loaded, and the folder of the copies Chrome
#: loads, both in the profile's own folder beside Chrome's: a run's commands
#: reach neither (the profile is a guarded path).
RECORD_NAME = "max-extensions.json"
COPIES_NAME = "max-extensions"
_COPY_MODE = 0o700


class CdpSender(Protocol):
    """One DevTools Protocol session, as the loader needs it."""

    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object] | None: ...


@dataclass(frozen=True, slots=True)
class PlacedCopy:
    """A new copy of an extension folder where Chrome loads it from, and the
    earlier copy of the same folder, moved aside until Chrome loaded the new one
    (:func:`keep_copy`), or put back when it did not (:func:`undo_copy`)."""

    folder: str
    previous: str | None


def tree_facts(folder: Path) -> TreeFacts:
    """What ``folder`` holds, no link followed and a repository's history left
    out: a link, or anything that is neither a folder nor a regular file (a pipe
    would hold the copy up), is listed as a link. Blocking."""
    files = 0
    size = 0
    links: list[str] = []
    for root, dirs, names in os.walk(folder, followlinks=False):
        dirs[:] = [name for name in dirs if name not in LEFT_OUT]
        for name in dirs:
            entry = Path(root) / name
            if entry.is_symlink():
                links.append(str(entry.relative_to(folder)))
        for name in names:
            entry = Path(root) / name
            status = entry.lstat()
            if stat.S_ISREG(status.st_mode):
                files += 1
                size += status.st_size
            else:
                links.append(str(entry.relative_to(folder)))
    return TreeFacts(files=files, size=size, links=tuple(links))


def place_copy(source: Path, profile: Path) -> PlacedCopy:
    """Copy the resolved extension folder ``source`` to where Chrome loads it
    from, the earlier copy of it moved aside, not deleted. The folder must hold
    a ``manifest.json`` and no link, and must not be larger than an extension;
    the copy is judged again once made, so a link put into the folder while it
    was copied is not loaded. Blocking."""
    manifest_refusal(source)
    copies = profile / COPIES_NAME
    destination = copies / copy_folder_name(source)
    token = secrets.token_hex(4)
    staging = copies / f".{destination.name}.{token}"
    previous = copies / f".{destination.name}.previous-{token}"
    if refused := folder_refusal(source, tree_facts(source)):
        raise ExtensionRefusedError(refused)
    try:
        copies.mkdir(mode=_COPY_MODE, parents=True, exist_ok=True)
        try:
            shutil.copytree(
                source, staging, symlinks=True, ignore=shutil.ignore_patterns(*LEFT_OUT)
            )
            if refused := folder_refusal(source, tree_facts(staging)):
                raise ExtensionRefusedError(refused)
            had_previous = destination.exists()
            if had_previous:
                os.replace(destination, previous)
            os.replace(staging, destination)
        finally:
            # The earlier copy moved aside and no new copy in its place: it goes
            # back, so that the record still names a copy Chrome loaded.
            if previous.exists() and not destination.exists():
                os.replace(previous, destination)
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
    except OSError as error:
        raise ExtensionRefusedError(
            f"Max could not copy {source} into its browser profile ({error})."
        ) from error
    return PlacedCopy(folder=str(destination), previous=str(previous) if had_previous else None)


def keep_copy(placed: PlacedCopy) -> None:
    """Chrome loaded the new copy: the earlier one goes. Blocking."""
    if placed.previous is not None:
        shutil.rmtree(placed.previous, ignore_errors=True)


def undo_copy(placed: PlacedCopy) -> None:
    """Chrome did not load the new copy: it goes, and the earlier copy, if there
    was one, is put back where it was, so that a failed first load leaves
    nothing behind. Blocking."""
    shutil.rmtree(placed.folder, ignore_errors=True)
    if placed.previous is not None:
        os.replace(placed.previous, placed.folder)


def remove_copy(profile: Path, record: LoadedExtension) -> None:
    """Delete the copy of ``record``, one of the profile's copies (a record names
    no other folder). Blocking."""
    folder = Path(record.folder)
    if folder.parent != profile / COPIES_NAME:
        raise ExtensionRefusedError(
            f"The record of the extension {record.id} names a folder outside Max's copies "
            f"({folder}), so Max removed nothing. Ask the owner to delete that folder."
        )
    if folder.exists():
        shutil.rmtree(folder)


def read_records(profile: Path) -> tuple[LoadedExtension, ...]:
    """The extensions recorded in ``profile`` (none when it has no record).
    Blocking."""
    path = profile / RECORD_NAME
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ()
    except OSError as error:
        raise ExtensionRefusedError(
            f"The record of Max's extensions ({path}) could not be read ({error})."
        ) from error
    return records_from_json(text, path)


def write_records(profile: Path, records: tuple[LoadedExtension, ...]) -> None:
    """Keep ``records`` as the extensions of ``profile``, the file written whole
    or not at all. Blocking."""
    path = profile / RECORD_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_name(f".{path.name}.{secrets.token_hex(4)}")
    try:
        staging.write_text(records_json(records), encoding="utf-8")
        os.chmod(staging, 0o600)
        os.replace(staging, path)
    except OSError as error:
        staging.unlink(missing_ok=True)
        raise ExtensionRefusedError(
            f"Max could not write the record of its extensions ({path}: {error})."
        ) from error


class ExtensionLoader:
    """The extensions of one browser profile, loaded through one CDP session.

    ``open_cdp`` returns the browser-level session, made on first use; the
    session it hands back is kept by the caller (``ChromeSession``), which
    detaches it at close.
    """

    def __init__(self, profile: Path, open_cdp: Callable[[], Awaitable[CdpSender]]) -> None:
        self._profile = profile
        self._open_cdp = open_cdp

    async def records(self) -> tuple[LoadedExtension, ...]:
        """The extensions recorded in the profile, in load order."""
        return await asyncio.to_thread(read_records, self._profile)

    async def load(self, source: Path) -> LoadedExtension:
        """Copy ``source`` into the profile and load the copy into Chrome. A
        load Chrome refuses leaves no copy behind. The record is written by
        :meth:`remember`, after the ``persistence`` approval."""
        resolved = source.expanduser().resolve()
        await asyncio.to_thread(manifest_refusal, resolved)
        placed = await asyncio.to_thread(place_copy, resolved, self._profile)
        try:
            answer = await self._send("Extensions.loadUnpacked", {"path": placed.folder})
            listing = await self._send("Extensions.getExtensions")
            loaded = loaded_from(listing, str(answer.get("id", "")), resolved, Path(placed.folder))
        except BaseException:
            await asyncio.to_thread(undo_copy, placed)
            raise
        await asyncio.to_thread(keep_copy, placed)
        return loaded

    async def remember(self, loaded: LoadedExtension) -> None:
        """Record ``loaded`` as an extension of this profile, so that it is
        loaded again at each start of Chrome."""
        kept = with_loaded(await self.records(), loaded)
        await asyncio.to_thread(write_records, self._profile, kept)

    async def remove(self, extension_id: str) -> LoadedExtension:
        """Delete the copy of ``extension_id`` and its record; Chrome keeps it
        loaded until its next start."""
        records = await self.records()
        record = find_record(records, extension_id)
        await asyncio.to_thread(remove_copy, self._profile, record)
        await asyncio.to_thread(write_records, self._profile, without(records, extension_id))
        return record

    async def reload_at_start(self) -> dict[str, str]:
        """Load the recorded copies again as Chrome starts.

        The answer is the id of each extension that did not load, with the
        reason; a start never fails over one of them, and a damaged record is
        logged and loads none (the next load writes a new record).
        """
        try:
            records = await self.records()
        except ExtensionRefusedError as error:
            _LOG.warning("browser_extensions_record_damaged", extra={"error": str(error)})
            return {}
        missed: dict[str, str] = {}
        for record in records:
            folder = Path(record.folder)
            if not folder.is_dir():
                missed[record.id] = f"its copy {folder} is gone"
                continue
            try:
                await self._send("Extensions.loadUnpacked", {"path": str(folder)})
            except BrowserDriverError as error:
                missed[record.id] = str(error)
        if missed:
            _LOG.warning("browser_extensions_not_reloaded", extra={"missed": missed})
        return missed

    async def _send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object]:
        """``method`` on the browser-level session; Chrome's answer, or a
        driver error that says what Chrome was asked."""
        cdp = await self._open_cdp()
        try:
            answer = await cdp.send(method, params)
        except PlaywrightError as error:
            raise BrowserDriverError(f"Chrome did not answer {method}: {error}") from error
        return answer or {}
