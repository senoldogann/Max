"""Task 577: the reply stream exposes actual route outcomes without result contents."""

import json

from maxd.providers.base import ToolResult
from maxd.providers.claude_cli.parse import ReplyStream
from maxd.providers.events import event_to_dict


def test_a_failed_route_then_a_distinct_route_exposes_two_redacted_steps() -> None:
    stream = ReplyStream()

    def called(tool_id: str, name: str) -> None:
        stream.parse(
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "id": tool_id,
                                "name": name,
                                "input": {"url": "https://example.test/private"},
                            }
                        ]
                    },
                }
            )
        )

    def returned(tool_id: str, failed: bool) -> list[object]:
        # ToolResult is the internal digest event (task 338); it never
        # reaches the apps, so only the serialised events are compared.
        return [
            event_to_dict(e)
            for e in stream.parse(
                json.dumps(
                    {
                        "type": "user",
                        "message": {
                            "content": [
                                {
                                    "type": "tool_result",
                                    "tool_use_id": tool_id,
                                    "is_error": failed,
                                    "content": "private text not for this event",
                                }
                            ]
                        },
                    }
                )
            )
            if not isinstance(e, ToolResult)
        ]

    called("a", "mcp__max__web_fetch")
    assert returned("a", True) == [
        {"type": "recovery_step", "id": "a", "channel": "web_read", "failed": True}
    ]
    called("a", "mcp__max__web_fetch")
    assert returned("a", True) == []
    called("b", "mcp__max__web_search")
    assert returned("b", False) == [
        {"type": "recovery_step", "id": "b", "channel": "web_search", "failed": False}
    ]
    assert returned("unknown", False) == []
    called("c", "mcp__max__browser_navigate")
    assert len(returned("c", False)) == 1
    called("d", "mcp__max__browser_navigate")
    assert returned("d", False) == []
