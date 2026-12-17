"""Downscaled copies of stored images for the library grid (task 871).

The grid must not download originals, so the first ask decodes the stored
image once, shrinks it and caches the result on disk; later asks serve the
cache file. The cache lives in ``attachments/thumbnails/``, inside the
tree the owner erase already deletes whole (docs/privacy.md), and a name
carries the attachment id, the size token and the source digest, so a
replaced source never serves a stale copy. Deleting the attachment clears
its entries (:func:`clear_thumbnails`, called by every store path that
unlinks an original: upload delete, conversation delete, edit and
ask-again), and the store's sweep removes any entry whose attachment has
no row (:func:`remove_orphan_thumbnails`), so a thumbnail published just
after its row went does not outlive it.

Decoding is the one place the engine reads pixels: Pillow is already a
dependency for the desktop sight, and the header is checked before any
pixel is decoded, so a decompression bomb is refused from its claimed
dimensions. Stored images are capped at upload (``MAX_IMAGE_EDGE``); the
same cap here refuses a file swapped in behind the store's back.
"""

import os
import tempfile
from pathlib import Path
from typing import Literal

from PIL import Image, UnidentifiedImageError

from maxd.attachments.limits import MAX_IMAGE_EDGE
from maxd.attachments.records import AttachmentRecord

ThumbnailSize = Literal["small", "medium"]

#: The longest edge each size token shrinks to, in pixels. Fixed tokens,
#: never free pixel values, so the cache holds at most two files per image.
THUMBNAIL_EDGES: dict[ThumbnailSize, int] = {"small": 256, "medium": 768}

#: The cache's total bound; over it the least recently served entries go.
MAX_THUMBNAIL_CACHE_BYTES = 64 * 1024 * 1024

_CACHE_DIR = "thumbnails"

#: Length of the attachment id (a canonical UUID) a cache file name starts with.
_ID_LENGTH = 36


class NotAnImage(Exception):
    """The attachment is not an image, so it has no thumbnail."""


class ImageTooLargeToDecode(Exception):
    """The header claims more pixels than a stored image may hold."""


class ThumbnailSourceGone(Exception):
    """The row exists but its file does not, as on the download route."""


def cache_dir(root: Path) -> Path:
    """Where thumbnails of the attachments under ``root`` are cached."""
    return root / _CACHE_DIR


def _cache_path(root: Path, record: AttachmentRecord, size: ThumbnailSize) -> Path:
    return cache_dir(root) / f"{record.id}-{size}-{record.sha256[:16]}.jpg"


def clear_thumbnails(root: Path, attachment_id: str) -> None:
    """Remove every cached thumbnail of one attachment, if any exist."""
    directory = cache_dir(root)
    if not directory.is_dir() or directory.is_symlink():
        return
    for path in directory.glob(f"{attachment_id}-*.jpg"):
        path.unlink(missing_ok=True)


def remove_orphan_thumbnails(root: Path, known_ids: set[str]) -> int:
    """Remove cache files whose attachment id has no row; return how many went."""
    directory = cache_dir(root)
    if not directory.is_dir() or directory.is_symlink():
        return 0
    removed = 0
    for path in directory.glob("*.jpg"):
        if path.name[:_ID_LENGTH] not in known_ids:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


def thumbnail(root: Path, record: AttachmentRecord, size: ThumbnailSize) -> Path:
    """The cached thumbnail file for ``record`` at ``size``, making it once.

    Raises :class:`NotAnImage` for a non-image, :class:`ThumbnailSourceGone`
    when the stored file is missing and :class:`ImageTooLargeToDecode`
    when the header claims dimensions no stored image may have.
    """
    if record.kind != "image":
        raise NotAnImage(record.kind)
    # The original is checked before the cache, so a thumbnail never
    # outlives the file the download route already answers 404 for.
    source = root / record.id
    if not source.is_file():
        raise ThumbnailSourceGone(record.id)
    cached = _cache_path(root, record, size)
    if cached.is_file() and not cached.is_symlink() and cached.stat().st_size > 0:
        os.utime(cached)  # A hit is a use: the prune keeps what is served.
        return cached
    edge = THUMBNAIL_EDGES[size]
    try:
        with Image.open(source, formats=["JPEG", "PNG"]) as image:
            if image.format not in ("JPEG", "PNG"):
                raise NotAnImage(str(image.format))
            width, height = image.size
            if max(width, height) > MAX_IMAGE_EDGE or width * height > MAX_IMAGE_EDGE**2:
                raise ImageTooLargeToDecode(f"{width}x{height}")
            image.thumbnail((edge, edge))
            flattened = _flatten(image)
    except Image.DecompressionBombError:
        raise ImageTooLargeToDecode("decompression bomb") from None
    except UnidentifiedImageError:
        raise NotAnImage("unreadable") from None
    directory = cache_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    _publish(directory, cached, flattened)
    _prune(directory, keep=cached)
    return cached


def _flatten(image: Image.Image) -> Image.Image:
    """``image`` as RGB, transparency laid on white, for a JPEG cache file."""
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return image.convert("RGB")


def _publish(directory: Path, cached: Path, image: Image.Image) -> None:
    """Write ``image`` beside its cache name and rename it into place."""
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            image.save(file, "JPEG", quality=80)
        os.replace(temporary, cached)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _prune(directory: Path, keep: Path) -> None:
    """Drop least recently served entries until the cache fits its bound."""
    entries = [
        (path.stat().st_mtime, path.stat().st_size, path)
        for path in directory.glob("*.jpg")
        if path.is_file() and not path.is_symlink()
    ]
    total = sum(entry[1] for entry in entries)
    for _mtime, size, path in sorted(entries):
        if total <= MAX_THUMBNAIL_CACHE_BYTES:
            return
        if path == keep:
            continue
        path.unlink(missing_ok=True)
        total -= size
