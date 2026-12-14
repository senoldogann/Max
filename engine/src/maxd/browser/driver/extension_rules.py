"""Rules for an unpacked Chrome extension Max loads into its own Chrome (task 560).

Ported from Dot's ``src/dotagent/browser/extensions.py`` at ``c72dfdb3e``,
cut down to what Max does today. Chrome loads an unpacked extension over the
DevTools Protocol (``Extensions.loadUnpacked``) and forgets it at its next
start, so Max keeps a record of the extensions the owner approved in its
profile and loads them again each time it starts Chrome. Chrome loads a copy
Max made of the folder (``max-extensions/<name>-<hash>`` in the profile): the
code that runs at the next start is the code that was approved, not whatever
the folder holds by then. An extension loaded without the ``persistence``
approval is not recorded, so it is gone at that next start.

Dot refuses an extension while the iPhone is on, because an extension's
service worker sends requests no rule reads and would reach WebDriverAgent.
Max has no phone-side WebDriverAgent, so that refusal has no counterpart here.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

#: What an extension folder must hold, and what a copy leaves out.
MANIFEST_NAME = "manifest.json"
LEFT_OUT = (".git",)
#: The largest folder Max copies as an extension: an extension is scripts, a
#: manifest and a few pictures, so a folder past this is not one (a home folder
#: named by mistake), and is refused before it is copied.
MAX_EXTENSION_FILES = 5000
MAX_EXTENSION_BYTES = 64 * 1024 * 1024
#: Chrome's id for an unpacked extension: 32 letters in a-p.
EXTENSION_ID_PATTERN = "^[a-p]{32}$"

_NOT_IN_A_FOLDER_NAME = re.compile(r"[^A-Za-z0-9_-]+")
_FOLDER_NAME_CHARS = 40
_SOURCE_HASH_CHARS = 12


class ExtensionRefusedError(Exception):
    """An extension folder or record Max refuses; the message is the whole tool
    result, so it says what the model has to do next."""


@dataclass(frozen=True, slots=True)
class TreeFacts:
    """What a folder holds, as far as a copy of it is judged."""

    files: int
    size: int
    links: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LoadedExtension:
    """An extension Max loaded: Chrome's id and the name and version Chrome read
    from its manifest, the folder the owner named, and the copy Chrome loads."""

    id: str
    name: str
    version: str
    source: str
    folder: str


def manifest_refusal(source: Path) -> str | None:
    """Why ``source`` is not an extension folder, or ``None`` when it may be.

    The folder itself must be a real folder, and its ``manifest.json`` a real
    file: a link there would load files nobody approved.
    """
    if source.is_symlink():
        raise ExtensionRefusedError(
            f"{source} is a symbolic link. Max loads an extension from the real folder: "
            "name the folder that holds the extension's manifest.json."
        )
    if not source.is_dir():
        raise ExtensionRefusedError(
            f"{source} is not a folder. Name the folder of the unpacked extension, "
            f"the one that holds its {MANIFEST_NAME}."
        )
    manifest = source / MANIFEST_NAME
    if manifest.is_symlink() or not manifest.is_file():
        raise ExtensionRefusedError(
            f"{source} holds no {MANIFEST_NAME}, so it is not an unpacked extension. "
            "Name the folder that holds its manifest.json; a repository may keep it "
            "in a subfolder such as dist or extension."
        )
    return None


def folder_refusal(source: Path, facts: TreeFacts) -> str | None:
    """Why the folder ``source``, holding ``facts``, is not copied as an
    extension, or ``None`` when it may be: a link in it (Chrome would follow it
    out of the copy to a file nobody approved), or more files or bytes than an
    extension has."""
    if facts.links:
        shown = ", ".join(facts.links[:10])
        return (
            f"{source} holds symbolic links or special files ({shown}), which Max does not "
            "copy into an extension. Copy the files they point to into the folder instead."
        )
    if facts.files > MAX_EXTENSION_FILES or facts.size > MAX_EXTENSION_BYTES:
        megabytes = MAX_EXTENSION_BYTES // (1024 * 1024)
        return (
            f"{source} is too large to be an extension (at most {MAX_EXTENSION_FILES} files "
            f"and {megabytes} MB; it has {facts.files} files and {facts.size} bytes). Name the "
            "folder that holds the extension's manifest.json."
        )
    return None


def copy_folder_name(source: Path) -> str:
    """The name of the copy of the resolved extension folder ``source``: its own
    name made safe, and a hash of its whole path, so two folders of one name
    keep two copies and the same folder always has the same copy. Chrome derives
    an unpacked extension's id from the path it loads, so the id stays the same
    across loads and starts."""
    readable = _NOT_IN_A_FOLDER_NAME.sub("-", source.name).strip("-")[:_FOLDER_NAME_CHARS]
    digest = hashlib.sha256(str(source).encode("utf-8")).hexdigest()[:_SOURCE_HASH_CHARS]
    return f"{readable or 'extension'}-{digest}"


def loaded_from(
    listing: Mapping[str, object], extension_id: str, source: Path, folder: Path
) -> LoadedExtension:
    """The record of the extension ``extension_id`` that Chrome just loaded from
    ``folder`` (the copy of ``source``), with its name and version as Chrome's
    ``Extensions.getExtensions`` listing gives them."""
    for listed in _listed(listing):
        if listed.id == extension_id:
            return LoadedExtension(
                id=listed.id,
                name=listed.name,
                version=listed.version,
                source=str(source),
                folder=str(folder),
            )
    raise ExtensionRefusedError(
        f"Chrome said it loaded the extension {extension_id} but does not list it, so Max "
        "cannot say what it loaded. Ask the owner to look at Chrome's chrome://extensions, "
        "then call browser_extension_list."
    )


def _listed(listing: Mapping[str, object]) -> tuple[LoadedExtension, ...]:
    """Chrome's answer to ``Extensions.getExtensions`` as the records it names,
    or an error when the answer is not the shape Max knows."""
    raw = listing.get("extensions")
    if not isinstance(raw, list):
        raise ExtensionRefusedError(
            "Chrome answered Extensions.getExtensions in a form Max does not know, so Max "
            "cannot list the extensions of this browser."
        )
    found: list[LoadedExtension] = []
    for item in cast(list[object], raw):
        if not isinstance(item, dict):
            continue
        entry = cast(dict[str, object], item)
        found.append(
            LoadedExtension(
                id=str(entry.get("id", "")),
                name=str(entry.get("name", "")),
                version=str(entry.get("version", "")),
                source="",
                folder="",
            )
        )
    return tuple(found)


def with_loaded(
    records: tuple[LoadedExtension, ...], loaded: LoadedExtension
) -> tuple[LoadedExtension, ...]:
    """``records`` with ``loaded`` in it: in the place of a record of the same id
    or the same copy (the folder loaded again), else last."""
    kept = tuple(
        record for record in records if record.id != loaded.id and record.folder != loaded.folder
    )
    return (*kept, loaded)


def without(records: tuple[LoadedExtension, ...], extension_id: str) -> tuple[LoadedExtension, ...]:
    """``records`` without the extension ``extension_id``."""
    return tuple(record for record in records if record.id != extension_id)


def find_record(records: tuple[LoadedExtension, ...], extension_id: str) -> LoadedExtension:
    """The record of ``extension_id``; an error that lists the ids there are when
    it is not one of them."""
    for record in records:
        if record.id == extension_id:
            return record
    if records:
        ids = ", ".join(record.id for record in records)
        raise ExtensionRefusedError(
            f"No extension {extension_id} was loaded by Max. The ids it loaded are: {ids}. "
            "browser_extension_list shows them with their names."
        )
    raise ExtensionRefusedError(
        f"No extension is loaded by Max, so there is none with the id {extension_id}. "
        "browser_extension_load loads one."
    )


def records_json(records: tuple[LoadedExtension, ...]) -> str:
    """The record file's text for ``records``: one object per extension, and a
    newline at the end."""
    body = {"extensions": [asdict(record) for record in records]}
    return json.dumps(body, indent=2, ensure_ascii=False) + "\n"


def records_from_json(text: str, path: Path) -> tuple[LoadedExtension, ...]:
    """The records in ``text``, the record file ``path``; a text Max cannot read
    is refused with what the owner has to do instead of losing the record
    silently."""
    try:
        body = json.loads(text)
        raw = body["extensions"]
        records = tuple(
            LoadedExtension(
                id=str(item["id"]),
                name=str(item["name"]),
                version=str(item["version"]),
                source=str(item["source"]),
                folder=str(item["folder"]),
            )
            for item in raw
        )
    except (ValueError, KeyError, TypeError) as error:
        raise ExtensionRefusedError(
            f"The record of Max's extensions ({path}) cannot be read ({error}), so Max loaded "
            "none of them. Ask the owner to delete that file and load the extensions again."
        ) from error
    return records
