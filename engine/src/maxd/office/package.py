"""Which Office file a name and its first bytes make, and what a package may unpack to.

An Office Open XML file is a zip package. Its size on disk says nothing of
what its parts hold once unpacked, so a package is refused before it is read
when its parts, as they declare themselves, hold more than
:data:`MAX_PACKAGE_BYTES` in all, when one holds more than
:data:`MAX_PART_BYTES` or, if it is XML that its reader builds a tree of,
:data:`MAX_XML_PART_BYTES`, when tree XML parts hold more than
:data:`MAX_XML_TREE_BYTES` together, when a part of 1 MiB or more is packed
tighter than :data:`MAX_RATIO` to one, or when it has more than
:data:`MAX_PARTS` parts. Each part is then unpacked in chunks, up to its
declared size, so a part that declares less than it holds is refused here
and not read whole by its reader. The rules are Dot's (item 693), ported.
"""

import io
import zipfile
from pathlib import PurePath
from typing import Literal

type OfficeKind = Literal["document", "workbook", "presentation"]

OFFICE_SUFFIXES: dict[str, OfficeKind] = {
    ".docx": "document",
    ".xlsx": "workbook",
    ".xlsm": "workbook",
    ".pptx": "presentation",
}
#: The formats of before 2007, and the one to save each as.
_OLD_SUFFIXES: dict[str, str] = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}
_NAMES: dict[OfficeKind, str] = {
    "document": "Word document",
    "workbook": "Excel workbook",
    "presentation": "presentation",
}
ZIP_MAGIC: bytes = b"PK\x03\x04"
#: The first bytes of an OLE compound file: an Office file of before 2007,
#: or one of Office Open XML locked with a password.
_OLE_MAGIC: bytes = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
#: The ways a part of an Office file is packed that every program writing one uses.
_PACKED: frozenset[int] = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_LOCKED_PART: int = 0x1
MAX_PACKAGE_BYTES: int = 200 * 1024 * 1024
MAX_PART_BYTES: int = 64 * 1024 * 1024
MAX_XML_PART_BYTES: int = 16 * 1024 * 1024
MAX_XML_TREE_BYTES: int = 24 * 1024 * 1024
MAX_RATIO: int = 200
_RATIO_FROM_BYTES: int = 1024 * 1024
MAX_PARTS: int = 10_000
_STREAMED_PREFIX: str = "xl/worksheets/"
_XML_SUFFIXES: tuple[str, ...] = (".xml", ".rels", ".vml")
_CHUNK_BYTES: int = 64 * 1024


def office_kind(name: str, head: bytes) -> OfficeKind | None:
    """What kind of Office file ``name`` is, by its suffix, when its first bytes are
    those of a zip package; ``None`` for any other file."""
    kind: OfficeKind | None = OFFICE_SUFFIXES.get(PurePath(name).suffix.lower())
    return kind if kind is not None and head.startswith(ZIP_MAGIC) else None


def unreadable_office_file(name: str, head: bytes) -> str | None:
    """Why ``name``, an Office file by its suffix, cannot be read, or ``None`` when it is
    no such file: one of before 2007, or one locked with a password."""
    suffix: str = PurePath(name).suffix.lower()
    newer: str | None = _OLD_SUFFIXES.get(suffix)
    if newer is not None:
        return f"a {suffix} file is of the format of before 2007; save it as {newer}"
    if suffix in OFFICE_SUFFIXES and head.startswith(_OLE_MAGIC):
        return f"the {suffix} file is locked with a password; save a copy without one"
    return None


def names_office_file(name: str) -> bool:
    """Whether ``name`` has the suffix of a Word, Excel or PowerPoint file, of Office
    Open XML or of before 2007."""
    suffix: str = PurePath(name).suffix.lower()
    return suffix in OFFICE_SUFFIXES or suffix in _OLD_SUFFIXES


def _megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):.0f} MB"


def package_problem(kind: OfficeKind, data: bytes) -> str | None:
    """Why the parts of the zip package ``data`` cannot be read, or ``None`` when each is
    packed as Office packs its parts, none is locked and the package unpacks to no more
    than Max reads."""
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        parts: list[zipfile.ZipInfo] = package.infolist()
        if len(parts) > MAX_PARTS:
            return f"it has {len(parts)} parts, more than Max reads"
        declared: int = 0
        tree_bytes: int = 0
        for part in parts:
            if part.flag_bits & _LOCKED_PART:
                return f"its part {part.filename} is locked"
            if part.compress_type not in _PACKED:
                return f"its part {part.filename} is packed in a way Office does not use"
            name: str = part.filename
            streamed_sheet: bool = (
                kind == "workbook"
                and name.startswith(_STREAMED_PREFIX)
                and "/" not in name[len(_STREAMED_PREFIX) :]
                and name.endswith(".xml")
            )
            size_limit: int = MAX_PART_BYTES
            if name.lower().endswith(_XML_SUFFIXES) and not streamed_sheet:
                size_limit = MAX_XML_PART_BYTES
                tree_bytes += part.file_size
            if part.file_size > size_limit:
                return (
                    f"its part {name} unpacks to {_megabytes(part.file_size)}, "
                    "more than Max reads of one part"
                )
            if (
                part.file_size >= _RATIO_FROM_BYTES
                and part.file_size > part.compress_size * MAX_RATIO
            ):
                return (
                    f"its part {name} is packed to a size that is {MAX_RATIO} times "
                    "smaller or less than it unpacks to"
                )
            declared += part.file_size
        if declared > MAX_PACKAGE_BYTES:
            return f"its parts unpack to {_megabytes(declared)} in all, more than Max reads"
        if tree_bytes > MAX_XML_TREE_BYTES:
            return (
                f"its XML parts unpack to {_megabytes(tree_bytes)} in all, "
                "more than Max reads into trees"
            )
        unpacked: int = 0
        for part in parts:
            read: int = 0
            with package.open(part) as handle:
                while chunk := handle.read(_CHUNK_BYTES):
                    read += len(chunk)
                    unpacked += len(chunk)
                    if read > part.file_size or unpacked > MAX_PACKAGE_BYTES:
                        return f"its part {part.filename} unpacks to more than it says"
    return None


def kind_name(kind: OfficeKind) -> str:
    """The kind in words, for an error or a result."""
    return _NAMES[kind]
