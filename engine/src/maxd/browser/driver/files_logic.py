"""Pure: names, sizes and notices for a run's downloads and file choosers (task 257).

A download's name comes from the page, so it is cut to one safe file name
before it touches the run's folder, and every notice that quotes it is read
inside the untrusted fence like the rest of the page's words.
"""

import re
from urllib.parse import urlsplit

#: The largest download Max keeps; a larger one is cancelled.
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
#: Longest file name Max writes, in characters (APFS allows 255 bytes).
_NAME_CHARS = 120
_UNSAFE = re.compile(r"[\x00-\x1f\x7f/\\:]")
_RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def is_safe_run_id(run_id: str) -> bool:
    """Whether a run id can name a folder on its own (no separators, no dots)."""
    return _RUN_ID.fullmatch(run_id) is not None


def safe_file_name(suggested: str) -> str:
    """One file name from a page's suggestion: no folders, no hidden or control names."""
    last = re.split(r"[/\\]", suggested)[-1]
    cleaned = _UNSAFE.sub("_", last).strip().lstrip(".").strip()
    if not cleaned:
        return "download"
    if len(cleaned) <= _NAME_CHARS:
        return cleaned
    stem, dot, extension = cleaned.rpartition(".")
    if dot and stem and len(extension) <= 16:
        return stem[: _NAME_CHARS - len(extension) - 1] + "." + extension
    return cleaned[:_NAME_CHARS]


def unique_name(name: str, taken: frozenset[str]) -> str:
    """``name``, or ``name (n)`` before its extension, whichever is not taken yet."""
    if name not in taken:
        return name
    stem, dot, extension = name.rpartition(".")
    if not dot or not stem:
        stem, extension = name, ""
    suffix = f".{extension}" if extension else ""
    number = 1
    while f"{stem} ({number}){suffix}" in taken:
        number += 1
    return f"{stem} ({number}){suffix}"


def clip_to_viewport(
    box: tuple[float, float, float, float], width: float, height: float
) -> tuple[float, float, float, float] | None:
    """The part of a box (x, y, width, height) inside a viewport, or ``None`` when it has none."""
    x, y, box_width, box_height = box
    left = max(0.0, x)
    top = max(0.0, y)
    right = min(x + box_width, width)
    bottom = min(y + box_height, height)
    if right <= left or bottom <= top:
        return None
    return (left, top, right - left, bottom - top)


def format_size(size: int) -> str:
    """A byte count as people read it: 512 bytes, 1.5 KB, 12.0 MB."""
    if size < 1024:
        return f"{size} byte" + ("" if size == 1 else "s")
    value = float(size)
    for unit in ("KB", "MB", "GB"):
        value /= 1024
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
    raise AssertionError("unreachable")


def over_cap(received: int, total: int, cap: int) -> bool:
    """Whether a download has passed, or announced it will pass, ``cap`` bytes."""
    return received > cap or total > cap


def saved_notice(name: str, size: int) -> str:
    return (
        f'The page downloaded a file: "{name}" ({format_size(size)}). Max saved it in this '
        "run's downloads folder and did not open it."
    )


def too_large_notice(name: str, cap: int) -> str:
    return (
        f'The page started a download, "{name}", larger than {format_size(cap)}. '
        "Max cancelled it and kept nothing."
    )


def failed_notice(name: str, reason: str) -> str:
    return f'The download of "{name}" did not finish: {reason}. Max kept nothing.'


def still_downloading_notice(name: str) -> str:
    return f'The download of "{name}" is still in progress. Max reports it here once it ends.'


def chooser_notice(multiple: bool) -> str:
    count = "one or more files" if multiple else "one file"
    return (
        f"The page opened a file chooser for {count}. Answer it with browser_upload, or "
        "leave it; Max chose nothing yet."
    )


def source_url(url: str) -> str | None:
    """The URL a download came from, for its origin, or ``None`` (task 398).

    An http(s) or ``file:`` download came from the site that served
    it, not the page that linked to it: site B linking to site A's
    statement leaves the tab on B, and the file is A's all the same;
    a redirecting URL is the serving site's by the time it starts. A
    ``blob:`` download carries its maker's origin inside its URL
    (``blob:<origin>/<id>``), that frame's origin even inside a
    cross-origin iframe. A ``data:`` download is always unknown:
    its URL names no site, and the download event does not say which
    frame or window made it, so the tab it lands in cannot be
    credited with it -- not even when every frame in the tab is one
    site's, because another window can navigate an adopted popup to
    a ``data:`` download while the popup still shows that site, and
    a snapshot of the tab races that navigation anyway. Crediting
    the top page would let site A's file go back to site B unasked.
    Any other scheme is unknown too.
    """
    scheme = urlsplit(url).scheme.lower()
    if scheme in ("http", "https", "file"):
        return url
    if scheme == "blob":
        inner = url[len("blob:") :]
        if urlsplit(inner).scheme.lower() in ("http", "https", "file"):
            return inner
    return None
