"""Task 725 (dot's audit of main d7a237a5, msg 6847 finding 4): two hot paths.

Attachment preparation ran on the event loop; reply parsing rescanned the
whole reply per delta. The counter test pins a linear bound, no wall clock.
"""
# pyright: reportPrivateUsage=false

import asyncio
import base64
import json
import sys
import threading
from collections.abc import Sequence
from pathlib import Path

import pytest

from maxd.attachments.records import PromptAttachment
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, Done, ProviderEvent, TextDelta, Usage
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.providers.claude_cli import provider as provider_module
from maxd.providers.claude_cli.input import CliInput
from maxd.providers.claude_cli.parse import ReplyStream


def _start(message_id: str) -> str:
    event: dict[str, object] = {"type": "message_start", "message": {"id": message_id}}
    return json.dumps({"type": "stream_event", "event": event})


def _delta(text: str) -> str:
    delta = {"type": "text_delta", "text": text}
    event: dict[str, object] = {"type": "content_block_delta", "index": 0, "delta": delta}
    return json.dumps({"type": "stream_event", "event": event, "parent_tool_use_id": None})


def test_many_deltas_and_a_full_retry_compare_linearly() -> None:
    """2000 deltas, repeated by a retry and the assistant line, compare linearly."""
    chunks = [f"{index:04d}" for index in range(2000)]
    whole = "".join(chunks)
    stream = ReplyStream()
    events: list[ProviderEvent] = []
    for message_id in ("first", "retry"):
        events += stream.parse(_start(message_id))
        for chunk in chunks:
            events += stream.parse(_delta(chunk))
    block = [{"type": "text", "text": whole}]
    assistant: dict[str, object] = {"type": "assistant", "message": {"content": block}}
    result: dict[str, object] = {"type": "result", "is_error": False, "result": whole, "usage": {}}
    events += stream.parse(json.dumps(assistant)) + stream.parse(json.dumps(result))
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == whole
    assert events[-2:] == [Usage(0, 0), Done()]
    # One pass for the retry, one for the assistant line; the first compares nothing.
    assert stream.compared_chars <= 2 * len(whole)


_FAKE_CLAUDE = """import json, os, sys
from pathlib import Path
if sys.argv[1:] == ["--version"]:
    print("2.1.337 (Claude Code)"); sys.exit(0)
Path(sys.argv[0]).with_name(f"stdin-{os.getpid()}.bin").write_bytes(sys.stdin.buffer.read())
print(json.dumps({"type": "result", "is_error": False, "usage": {}}))
"""


def test_input_preparation_runs_off_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "fake-claude.py"
    script.write_text(f"#!{sys.executable}\n" + _FAKE_CLAUDE)
    script.chmod(0o755)
    threads: list[int] = []
    build_input = provider_module.build_input

    def recording(messages: Sequence[ChatMessage], nonce: str) -> CliInput:
        threads.append(threading.get_ident())
        return build_input(messages, nonce)

    monkeypatch.setattr(provider_module, "build_input", recording)
    provider = ClaudeSubscriptionProvider(executable=script, cwd=tmp_path)
    image = PromptAttachment("a1", "image", "photo.jpg", "image/jpeg", 4, b"\xff\xd8\xff\xd9")

    async def collect(messages: list[ChatMessage]) -> list[ProviderEvent]:
        return [event async for event in provider.stream(messages, "prompt", None, CLI_DEFAULT)]

    async def run() -> None:
        assert await collect([ChatMessage("user", "Look", (image,))]) == [Usage(0, 0), Done()]
        assert await collect([ChatMessage("user", "/literal")]) == [Usage(0, 0), Done()]

    asyncio.run(run())
    assert threads and all(thread != threading.get_ident() for thread in threads)
    payloads = sorted(path.read_bytes() for path in tmp_path.glob("stdin-*.bin"))
    assert len(payloads) == 2
    assert payloads[0] == b"User message (literal text):\n/literal"
    assert base64.b64encode(b"\xff\xd8\xff\xd9") in payloads[1]


def test_preparation_is_bounded_and_cancellation_keeps_the_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered: list[int] = []
    release = threading.Event()

    def blocking(messages: Sequence[ChatMessage], nonce: str) -> CliInput:
        entered.append(threading.get_ident())
        release.wait(5)
        return CliInput("hi", False)

    monkeypatch.setattr(provider_module, "build_input", blocking)
    provider = ClaudeSubscriptionProvider(Path("never-started"), Path("."))

    async def run() -> None:
        message = [ChatMessage("user", "hi")]
        tasks = [asyncio.create_task(provider._prepare(message)) for _ in range(3)]
        while len(entered) < 2:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        assert len(entered) == 2
        tasks[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks[0]
        await asyncio.sleep(0.05)
        assert len(entered) == 2
        release.set()
        assert await asyncio.gather(*tasks[1:]) == [(False, b"hi")] * 2
        assert len(entered) == 3

    asyncio.run(run())
