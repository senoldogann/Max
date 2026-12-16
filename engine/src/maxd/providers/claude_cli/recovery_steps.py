"""Redacted route outcomes from top-level Claude tool-result envelopes."""

from collections.abc import Mapping
from typing import cast

from maxd.providers.base import RecoveryChannel, RecoveryStep, ToolCall

_CHANNELS: dict[str, RecoveryChannel] = {
    "web_fetch": "web_read",
    "watch_video": "web_read",
    "web_search": "web_search",
    "browser_navigate": "browser",
    "browser_find": "browser",
    "desktop_look": "desktop",
    "desktop_search": "desktop",
    "desktop_point": "desktop",
    "calendar_events": "calendar",
}
_MAX_PENDING = 32
_MAX_ROWS = 3


class RecoverySteps:
    """Only show a failed lookup and up to two following results in the run."""

    def __init__(self) -> None:
        self._pending: dict[str, RecoveryChannel] = {}
        self._shown: set[str] = set()

    def observe(self, call: ToolCall) -> None:
        channel = _CHANNELS.get(call.name.lower())
        if (
            len(self._shown) == _MAX_ROWS
            or channel is None
            or len(call.id) > 160
            or call.id in self._shown
        ):
            return
        if call.id not in self._pending and len(self._pending) == _MAX_PENDING:
            self._pending.pop(next(iter(self._pending)))
        self._pending[call.id] = channel

    def results(self, envelope: Mapping[str, object]) -> list[RecoveryStep]:
        if envelope.get("parent_tool_use_id") is not None:
            return []
        message = envelope.get("message")
        blocks = (
            cast(dict[str, object], message).get("content") if isinstance(message, dict) else None
        )
        if not isinstance(blocks, list):
            return []
        output: list[RecoveryStep] = []
        for value in cast(list[object], blocks):
            if not isinstance(value, dict):
                continue
            block = cast(dict[str, object], value)
            if block.get("type") != "tool_result":
                continue
            call_id = block.get("tool_use_id")
            if not isinstance(call_id, str):
                continue
            channel = self._pending.pop(call_id, None)
            failed = block.get("is_error", False)
            if channel is None or not isinstance(failed, bool) or len(self._shown) == _MAX_ROWS:
                continue
            if failed or self._shown:
                output.append(RecoveryStep(call_id, channel, failed))
                self._shown.add(call_id)
        return output
