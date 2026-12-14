"""Unit tests for the pure captions reader behind watch_video (task 331)."""

import json
import threading

import pytest

from maxd.web.captions import (
    CaptionTrack,
    Cue,
    looks_like_vtt,
    page_caption_tracks,
    parse_vtt,
    pick_track,
    stamp,
    transcript,
    youtube_caption_tracks,
    youtube_video_id,
)
from support.waits import HANG_GUARD_SECONDS

_VTT = """WEBVTT
Kind: captions
Language: en

NOTE a note that is not a caption

STYLE
::cue { color: yellow }

1
00:00:01.000 --> 00:00:03.500 align:start
<v Ayla>Hello &amp; <b>welcome</b></v>

00:01:05.250 --> 00:01:07.000
Second line
spans two

01:02:03.000 --> 01:02:04.000
Late
"""


def test_a_vtt_file_reads_as_cues_without_notes_styles_or_tags() -> None:
    assert parse_vtt(_VTT) == (
        Cue(1.0, "Hello & welcome"),
        Cue(65.25, "Second line spans two"),
        Cue(3723.0, "Late"),
    )


def test_rolling_automatic_captions_do_not_repeat_a_line() -> None:
    rolling = (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:02.000\nfirst words\n\n"
        "00:00:02.000 --> 00:00:04.000\nfirst words\n<00:00:02.500><c>next</c> words\n\n"
        "00:00:04.000 --> 00:00:04.010\nnext words\n\n"
    )
    assert parse_vtt(rolling) == (Cue(0.0, "first words"), Cue(2.0, "next words"))


def test_the_transcript_stamps_each_cue() -> None:
    assert transcript(parse_vtt(_VTT)) == (
        "[0:01] Hello & welcome\n[1:05] Second line spans two\n[1:02:03] Late"
    )
    assert stamp(59.9) == "0:59"


def test_only_a_file_that_starts_with_webvtt_is_vtt() -> None:
    assert looks_like_vtt("﻿WEBVTT\n")
    assert not looks_like_vtt("<html>WEBVTT</html>")


@pytest.mark.parametrize(
    ("url", "video"),
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ?si=x", "dQw4w9WgXcQ"),
        ("https://m.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/watch?v=short", None),
        ("https://youtube.example.com/watch?v=dQw4w9WgXcQ", None),
        ("https://vimeo.com/123", None),
    ],
)
def test_a_youtube_address_names_its_video(url: str, video: str | None) -> None:
    assert youtube_video_id(url) == video


def test_the_watch_page_lists_its_caption_tracks_as_vtt_addresses() -> None:
    tracks = [
        {"baseUrl": "https://www.youtube.com/api/timedtext?v=x&lang=tr", "languageCode": "tr"},
        {
            "baseUrl": "https://www.youtube.com/api/timedtext?v=x&lang=en&kind=asr",
            "languageCode": "en",
            "kind": "asr",
        },
        {"baseUrl": "http://insecure.example/t", "languageCode": "de"},
    ]
    page = 'var p = {"captions":{"captionTracks":' + json.dumps(tracks) + ',"x":1}};'
    assert youtube_caption_tracks(page) == (
        CaptionTrack("https://www.youtube.com/api/timedtext?v=x&lang=tr&fmt=vtt", "tr", False),
        CaptionTrack(
            "https://www.youtube.com/api/timedtext?v=x&lang=en&kind=asr&fmt=vtt", "en", True
        ),
    )
    assert youtube_caption_tracks("<html>no player here</html>") == ()
    assert youtube_caption_tracks('"captionTracks": {broken') == ()
    # json.dumps puts a space after the colon; the page's own JSON may too.
    assert len(youtube_caption_tracks('{"captionTracks": ' + json.dumps(tracks) + "}")) == 2


def test_a_page_names_its_caption_tracks_but_not_its_chapters() -> None:
    page = (
        '<video><track kind="captions" src="/subs/en.vtt" srclang="en">'
        '<track src="tr.vtt" srclang="tr">'
        '<track kind="chapters" src="/chapters.vtt">'
        '<track kind="captions" src="javascript:alert(1)"></video>'
    )
    assert page_caption_tracks(page, "https://site.example/videos/one") == (
        CaptionTrack("https://site.example/subs/en.vtt", "en", False),
        CaptionTrack("https://site.example/videos/tr.vtt", "tr", False),
    )


def test_the_asked_language_wins_then_a_written_track() -> None:
    automatic_en = CaptionTrack("https://a/1", "en", True)
    written_tr = CaptionTrack("https://a/2", "tr", False)
    written_en = CaptionTrack("https://a/3", "en-GB", False)
    tracks = (automatic_en, written_tr, written_en)
    assert pick_track(tracks, "en") == written_en
    assert pick_track((automatic_en, written_tr), "en") == automatic_en
    assert pick_track(tracks, None) == written_tr
    assert pick_track((), "en") is None


def test_a_tag_scan_stops_at_the_next_open_bracket() -> None:
    """Found in review-526-r1: ``<[^>]*>`` let one tag run across every ``<`` to the
    next ``>``, which is quadratic on a line of ``<``. A tag now ends its scan at
    the next ``<``, so the stray ``<b`` stays text and only ``<c>`` is a tag."""
    cues = parse_vtt("WEBVTT\n\n00:00.000 --> 00:01.000\na<b<c>d\n")
    assert cues == (Cue(0.0, "a<bd"),)


def test_a_megabyte_line_of_open_brackets_is_read_without_a_hang() -> None:
    """Found in review-526-r1: a caption line of ``<`` with no ``>`` froze the engine
    for hours. The read runs in a thread and is waited on under the hang guard."""
    line = "<" * 1_000_000
    done: list[tuple[Cue, ...]] = []
    reader = threading.Thread(
        target=lambda: done.append(parse_vtt(f"WEBVTT\n\n00:00.000 --> 00:01.000\n{line}\n")),
        daemon=True,
    )
    reader.start()
    reader.join(HANG_GUARD_SECONDS)
    assert done == [(Cue(0.0, line),)]


def test_deeply_nested_caption_tracks_read_as_no_tracks() -> None:
    """Found in review-526-r1: 100k ``[`` after ``"captionTracks":`` raised
    RecursionError out of the tool instead of answering that there are no captions."""
    assert youtube_caption_tracks('{"captionTracks":' + "[" * 100_000) == ()
