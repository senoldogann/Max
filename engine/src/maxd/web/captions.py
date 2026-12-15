"""Captions as timestamped text: the pure half of ``watch_video`` (task 331).

Nothing here touches the network. The tool fetches a page and its caption
file; these functions find where the captions are and read them:

- :func:`youtube_video_id` names a YouTube video from its address, so the
  tool knows to look for the player's caption tracks;
- :func:`youtube_caption_tracks` reads the tracks the watch page lists
  (``"captionTracks"`` in its player response), each a timedtext address;
- :func:`page_caption_tracks` reads ``<track kind="captions|subtitles">``
  elements, which is how any other page names its VTT files;
- :func:`pick_track` chooses one track, preferring the asked language and a
  written track over an automatic one;
- :func:`parse_vtt` reads a WebVTT file into cues, and :func:`transcript`
  writes them as ``[m:ss] text`` lines.

A video with no tracks has no captions here. Nothing is guessed from the
title or the description, and nothing is downloaded instead.
"""

import html
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import cast
from urllib.parse import parse_qs, urljoin, urlsplit

#: The YouTube hosts whose addresses name a video.
_YOUTUBE_HOSTS: frozenset[str] = frozenset(
    {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
)
_VIDEO_ID: re.Pattern[str] = re.compile(r"^[A-Za-z0-9_-]{11}$")
_TIMING: re.Pattern[str] = re.compile(
    r"^\s*((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})\s+-->\s+((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})"
)
#: A tag inside a cue. ``[^<>]`` stops each try at the next ``<``, so a line of
#: ``<`` with no ``>`` is read in linear time (review-526-r1; ``[^>]`` was quadratic).
_TAG: re.Pattern[str] = re.compile(r"<[^<>]*>")
_CAPTION_KINDS: frozenset[str] = frozenset({"captions", "subtitles"})


@dataclass(frozen=True, slots=True)
class CaptionTrack:
    """One caption file a page names: where it is, its language, and whether it is automatic."""

    url: str
    language: str
    automatic: bool


@dataclass(frozen=True, slots=True)
class Cue:
    """One caption: when it starts, in seconds, and its plain text."""

    start: float
    text: str


def youtube_video_id(url: str) -> str | None:
    """The video id a YouTube address names, or ``None`` for any other address."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    candidate: str | None = None
    if host == "youtu.be":
        candidate = parts.path.strip("/").split("/")[0]
    elif host in _YOUTUBE_HOSTS:
        if parts.path == "/watch":
            candidate = parse_qs(parts.query).get("v", [""])[0]
        else:
            pieces = parts.path.strip("/").split("/")
            if len(pieces) >= 2 and pieces[0] in {"shorts", "embed", "live", "v"}:
                candidate = pieces[1]
    if candidate is None or not _VIDEO_ID.match(candidate):
        return None
    return candidate


def youtube_watch_url(video_id: str) -> str:
    """The watch page whose player response lists the video's caption tracks."""
    return f"https://www.youtube.com/watch?v={video_id}"


def _track_from(entry: object) -> CaptionTrack | None:
    if not isinstance(entry, dict):
        return None
    fields = cast(dict[str, object], entry)
    base = fields.get("baseUrl")
    language = fields.get("languageCode")
    if not isinstance(base, str) or not base.startswith("https://"):
        return None
    separator = "&" if "?" in base else "?"
    return CaptionTrack(
        url=f"{base}{separator}fmt=vtt",
        language=language if isinstance(language, str) else "",
        automatic=fields.get("kind") == "asr",
    )


def youtube_caption_tracks(page: str) -> tuple[CaptionTrack, ...]:
    """The caption tracks a YouTube watch page lists, in the page's order."""
    marker = page.find('"captionTracks":')
    if marker < 0:
        return ()
    start = marker + len('"captionTracks":')
    while start < len(page) and page[start].isspace():
        start += 1
    try:
        found, _ = json.JSONDecoder().raw_decode(page, start)
    except (ValueError, RecursionError):
        # Deeply nested brackets exhaust the decoder's recursion: no tracks.
        return ()
    if not isinstance(found, list):
        return ()
    tracks = (_track_from(entry) for entry in cast(list[object], found))
    return tuple(track for track in tracks if track is not None)


class _TrackParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "track":
            return
        named = {name: value or "" for name, value in attrs}
        kind = named.get("kind", "subtitles").lower() or "subtitles"
        if kind in _CAPTION_KINDS and named.get("src"):
            self.found.append((named["src"], named.get("srclang", "")))


def page_caption_tracks(page: str, page_url: str) -> tuple[CaptionTrack, ...]:
    """The ``<track>`` caption files a page names, as absolute http(s) addresses."""
    parser = _TrackParser()
    parser.feed(page)
    parser.close()
    tracks: list[CaptionTrack] = []
    for source, language in parser.found:
        address = urljoin(page_url, source.strip())
        if urlsplit(address).scheme in {"http", "https"}:
            tracks.append(CaptionTrack(address, language, automatic=False))
    return tuple(tracks)


def _language_matches(track: CaptionTrack, language: str | None) -> bool:
    if not language:
        return False
    wanted = language.lower()
    have = track.language.lower()
    return have == wanted or have.split("-")[0] == wanted.split("-")[0]


def pick_track(tracks: tuple[CaptionTrack, ...], language: str | None) -> CaptionTrack | None:
    """The track to read: the asked language first, then a written track, then the first."""
    if not tracks:
        return None

    def rank(indexed: tuple[int, CaptionTrack]) -> tuple[int, int, int]:
        index, track = indexed
        return (0 if _language_matches(track, language) else 1, int(track.automatic), index)

    return min(enumerate(tracks), key=rank)[1]


def looks_like_vtt(text: str) -> bool:
    """Whether ``text`` is a WebVTT file: its first line starts with ``WEBVTT``."""
    return text.lstrip("﻿").startswith("WEBVTT")


def _seconds(stamp: str) -> float:
    parts = stamp.replace(",", ".").split(":")
    total = 0.0
    for part in parts:
        total = total * 60 + float(part)
    return total


def _cue_text(lines: list[str]) -> list[str]:
    cleaned = (" ".join(html.unescape(_TAG.sub("", line)).split()) for line in lines)
    return [line for line in cleaned if line]


def parse_vtt(text: str) -> tuple[Cue, ...]:
    """The cues of a WebVTT file, in order; notes, styles and regions are skipped.

    Automatic captions repeat the previous line at the top of every cue (a
    rolling caption), so a line equal to the line just read is dropped.
    """
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    cues: list[Cue] = []
    last = ""
    for block in blocks:
        lines = block.split("\n")
        timing_at = next((i for i, line in enumerate(lines) if _TIMING.match(line)), None)
        if timing_at is None:
            continue
        match = _TIMING.match(lines[timing_at])
        if match is None:
            continue
        fresh: list[str] = []
        for line in _cue_text(lines[timing_at + 1 :]):
            if line != last:
                fresh.append(line)
            last = line
        if fresh:
            cues.append(Cue(_seconds(match.group(1)), " ".join(fresh)))
    return tuple(cues)


def stamp(seconds: float) -> str:
    """``m:ss``, or ``h:mm:ss`` from the first hour on."""
    whole = int(seconds)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def transcript(cues: tuple[Cue, ...]) -> str:
    """One ``[m:ss] text`` line per cue."""
    return "\n".join(f"[{stamp(cue.start)}] {cue.text}" for cue in cues)
