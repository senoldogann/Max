"""Synthetic OpenCode Go HTTP replies for an ordinary public garden query."""

import json

import httpx

GARDEN_URL = "https://example.test/garden"
GARDEN_QUERY = "What grows in the garden?"


class GardenWire:
    def __init__(self) -> None:
        self.bodies: list[str] = []

    def intercept(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append(request.content.decode())
        if len(self.bodies) == 1:
            call = {
                "index": 0,
                "id": "public-read",
                "type": "function",
                "function": {
                    "name": "web_fetch",
                    "arguments": json.dumps({"url": GARDEN_URL, "mode": "text"}),
                },
            }
            delta, finish = {"tool_calls": [call]}, "tool_calls"
        else:
            delta, finish = {"content": "Finished the request."}, "stop"
        choice = json.dumps({"choices": [{"delta": delta, "finish_reason": finish}]})
        return httpx.Response(200, text=f"data: {choice}\n\ndata: [DONE]\n\n")
