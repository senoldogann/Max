import json
import unittest

from maxd.providers._opencode_stream import (
    GoDone,
    GoEvent,
    GoStream,
    GoText,
    GoTool,
    InvalidGoStream,
)


def send(stream: GoStream, chunk: str | dict[str, object]) -> tuple[GoEvent, ...]:
    payload = chunk if isinstance(chunk, str) else json.dumps(chunk)
    assert stream.feed(f"data: {payload}") == ()
    return stream.feed("")


def choice(delta: dict[str, object] | None, reason: str | None) -> dict[str, object]:
    return {"choices": [{"index": 0, "delta": delta or {}, "finish_reason": reason}]}


def tool(index: int, part: str, call_id: str | None, name: str | None) -> dict[str, object]:
    return {"index": index, "id": call_id, "function": {"name": name, "arguments": part}}


class GoStreamTests(unittest.TestCase):
    def test_text_usage_and_end(self) -> None:
        stream = GoStream()
        self.assertEqual(send(stream, choice({"content": "Hello"}, None)), (GoText("Hello"),))
        send(stream, choice(None, "stop"))
        usage: dict[str, object] = {"prompt_tokens": 25, "completion_tokens": 2}
        send(stream, {"choices": [], "usage": usage})
        self.assertEqual(send(stream, "[DONE]"), (GoDone("stop", usage),))
        stream.end()

    def test_fragmented_and_multiple_tool_calls(self) -> None:
        stream = GoStream()
        send(
            stream,
            choice(
                {
                    "tool_calls": [
                        tool(1, '{"city":', "b", "weather"),
                        tool(0, '{"path":', "a", "list"),
                    ]
                },
                None,
            ),
        )
        send(
            stream,
            choice(
                {"tool_calls": [tool(0, '"/tmp"}', None, None), tool(1, '"Oulu"}', None, None)]},
                None,
            ),
        )
        self.assertEqual(send(stream, choice(None, "tool_calls")), ())
        self.assertEqual(
            send(stream, "[DONE]"),
            (
                GoTool("a", "list", {"path": "/tmp"}),
                GoTool("b", "weather", {"city": "Oulu"}),
                GoDone("tool_calls", None),
            ),
        )

    def test_invalid_json_and_invalid_arguments(self) -> None:
        with self.assertRaises(InvalidGoStream):
            send(GoStream(), "{")
        stream = GoStream()
        send(stream, choice({"tool_calls": [tool(0, "[]", "a", "list")]}, None))
        send(stream, choice(None, "tool_calls"))
        with self.assertRaises(InvalidGoStream):
            send(stream, "[DONE]")

    def test_no_usage_chunk_means_unknown_usage(self) -> None:
        stream = GoStream()
        send(stream, choice(None, "stop"))
        self.assertEqual(send(stream, "[DONE]"), (GoDone("stop", None),))

    def test_disconnect_does_not_release_tool(self) -> None:
        stream = GoStream()
        send(stream, choice({"tool_calls": [tool(0, "{}", "a", "list")]}, None))
        self.assertEqual(send(stream, choice(None, "tool_calls")), ())
        with self.assertRaises(InvalidGoStream):
            stream.end()

    def test_sse_comments_and_multiple_data_lines(self) -> None:
        stream = GoStream()
        for line in (": keepalive", 'data: {"choices":[', 'data: {"delta":{"content":"hi"}}]}'):
            self.assertEqual(stream.feed(line), ())
        self.assertEqual(stream.feed(""), (GoText("hi"),))

    def test_conflicting_finish_cannot_discard_tool_calls(self) -> None:
        stream = GoStream()
        send(stream, choice({"tool_calls": [tool(0, "{}", "a", "list")]}, "stop"))
        with self.assertRaises(InvalidGoStream):
            send(stream, "[DONE]")

    def test_non_function_tool_type_rejects_the_batch(self) -> None:
        stream = GoStream()
        call = {**tool(0, "{}", "a", "list"), "type": "custom"}
        with self.assertRaises(InvalidGoStream):
            send(stream, choice({"tool_calls": [call]}, "tool_calls"))
            send(stream, "[DONE]")

    def test_duplicate_object_key_rejects_the_batch(self) -> None:
        stream = GoStream()
        call = tool(0, '{"mode":"text","mode":"extract"}', "a", "web_fetch")
        send(stream, choice({"tool_calls": [call]}, "tool_calls"))
        with self.assertRaises(InvalidGoStream):
            send(stream, "[DONE]")

    def test_total_argument_bytes_are_bounded(self) -> None:
        stream = GoStream()
        with self.assertRaises(InvalidGoStream):
            for index in range(2):
                call = tool(
                    index,
                    json.dumps({"sample": "é" * 70_000}, ensure_ascii=False),
                    str(index),
                    "web_fetch",
                )
                send(stream, choice({"tool_calls": [call]}, None))
            send(stream, choice(None, "tool_calls"))
            send(stream, "[DONE]")
