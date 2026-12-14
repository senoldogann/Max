"""Unit tests for the watch_video tool: YouTube's caption tracks and the gate (task 331)."""

import asyncio
import json
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.taint_sources import taints_conversation
from maxd.agent.tools import watch_video
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.agent.tools.watch_video import NO_CAPTIONS, WatchVideoTools
from maxd.approvals.broker import ApprovalBroker
from maxd.net.fetch import Fetched
from maxd.store import ConversationStore, initialize_database
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate

_RUN = RunContext("current-run", "full_auto", None, "fixture-chat")
_WATCH = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
_TIMEDTEXT = "https://www.youtube.com/api/timedtext?v=dQw4w9WgXcQ&lang=en"
_VTT = b"WEBVTT\n\n00:00:03.000 --> 00:00:05.000\nNever gonna give you up\n"


def _player(tracks: list[dict[str, str]]) -> bytes:
    response = {"captions": {"playerCaptionsTracklistRenderer": {"captionTracks": tracks}}}
    return f"<html><script>var ytInitialPlayerResponse = {json.dumps(response)};</script>".encode()


class _Pages:
    """A fetcher that answers from a fixed map of addresses."""

    def __init__(self, answers: dict[str, tuple[str, bytes]]) -> None:
        self._answers = answers
        self.asked: list[str] = []

    async def get(self, url: str) -> Fetched:
        self.asked.append(url)
        media_type, body = self._answers.get(url, ("text/html", b""))
        status = 200 if url in self._answers else 404
        return Fetched(url, status, media_type, "utf-8", body, False, ())


def _watch(tools: WatchVideoTools, arguments: JsonObject, run: RunContext = _RUN) -> ToolResult:
    return asyncio.run(tools.watch(run, arguments))


def test_a_youtube_short_link_reads_the_watch_pages_automatic_captions() -> None:
    pages = _Pages(
        {
            _WATCH: (
                "text/html",
                _player([{"baseUrl": _TIMEDTEXT, "languageCode": "en", "kind": "asr"}]),
            ),
            f"{_TIMEDTEXT}&fmt=vtt": ("text/vtt", _VTT),
        }
    )
    result = _watch(WatchVideoTools(FullAutoGate(), pages), {"url": "https://youtu.be/dQw4w9WgXcQ"})
    assert not result.is_error, result.text
    assert "automatic captions" in result.text
    assert "[0:03] Never gonna give you up" in result.text
    assert pages.asked == [_WATCH, f"{_TIMEDTEXT}&fmt=vtt"]


def test_a_youtube_video_without_caption_tracks_is_not_guessed() -> None:
    pages = _Pages({_WATCH: ("text/html", b"<html><title>A song</title>no player</html>")})
    result = _watch(WatchVideoTools(FullAutoGate(), pages), {"url": _WATCH})
    assert result.is_error
    assert result.text == NO_CAPTIONS
    assert pages.asked == [_WATCH]


def test_an_empty_timedtext_answer_is_no_captions() -> None:
    pages = _Pages(
        {
            _WATCH: ("text/html", _player([{"baseUrl": _TIMEDTEXT, "languageCode": "en"}])),
            f"{_TIMEDTEXT}&fmt=vtt": ("text/vtt", b""),
        }
    )
    result = _watch(WatchVideoTools(FullAutoGate(), pages), {"url": _WATCH})
    assert result.is_error
    assert result.text == NO_CAPTIONS


def test_a_bad_language_or_a_missing_address_is_refused_before_any_fetch() -> None:
    pages = _Pages({})
    tools = WatchVideoTools(FullAutoGate(), pages)
    assert _watch(tools, {"url": _WATCH, "language": "english please"}).is_error
    assert _watch(tools, {}).is_error
    assert pages.asked == []


def test_a_blocked_web_browsing_never_reaches_the_fetcher(tmp_path: Path) -> None:
    """Through the real gate: watch_video is web browsing, like web_fetch."""
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    policy = PolicyStore(database)
    policy.patch("web_browsing", "block", policy.read().revision)
    tokens = RunTokens()
    run = RunContext("watch-run", "full_auto", None, "fixture-chat")
    tokens.mint(run)
    conversation = ConversationStore(database).create_conversation("watch")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            (run.run_id, conversation.id, "running", "2026-12-14T00:00:00+00:00"),
        )
    gate = ApprovalGate(ApprovalBroker(ApprovalStore(database), 600.0), tokens, policy)
    pages = _Pages({})
    result = _watch(WatchVideoTools(gate, pages), {"url": _WATCH}, run)
    assert result.is_error
    assert "Blocked by permissions: web_browsing" in result.text
    assert pages.asked == []


def test_captions_taint_the_conversation_and_a_drawing_does_not() -> None:
    assert taints_conversation("watch_video")
    assert taints_conversation("web_fetch")
    assert taints_conversation("browser_look")
    assert not taints_conversation("generate_image")
    # One registry (task 612, review-522-r1 finding 5): an earlier chat can
    # carry a page's words, so reading it back is a source too.
    assert taints_conversation("memory_recall")


def test_captions_and_the_watch_page_are_parsed_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Found in review-526-r1: parse_vtt ran on the event loop, so a hostile caption
    file froze every chat and the API until its regex finished."""
    threads: list[str] = []

    def recording(parse: Callable[..., object], name: str) -> Callable[..., object]:
        def wrapper(*args: object) -> object:
            threads.append(f"{name}:{threading.current_thread() is threading.main_thread()}")
            return parse(*args)

        return wrapper

    monkeypatch.setattr(watch_video, "parse_vtt", recording(watch_video.parse_vtt, "vtt"))
    monkeypatch.setattr(
        watch_video,
        "youtube_caption_tracks",
        recording(watch_video.youtube_caption_tracks, "tracks"),
    )
    pages = _Pages(
        {
            _WATCH: ("text/html", _player([{"baseUrl": _TIMEDTEXT, "languageCode": "en"}])),
            f"{_TIMEDTEXT}&fmt=vtt": ("text/vtt", _VTT),
        }
    )
    result = _watch(WatchVideoTools(FullAutoGate(), pages), {"url": _WATCH})
    assert not result.is_error, result.text
    assert threads == ["tracks:False", "vtt:False"]
