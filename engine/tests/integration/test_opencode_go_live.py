"""Run manually with MAX_RUN_LIVE=1 and a configured OpenCode Go key."""

import asyncio
import os
import sys

import httpx
import pytest

from maxd.providers._opencode_http import stream_go
from maxd.providers._opencode_stream import GoDone, GoText
from maxd.providers.secrets import Secrets


@pytest.mark.live
def test_opencode_go_live_stream() -> None:
    if os.environ.get("MAX_RUN_LIVE") != "1":
        pytest.skip("set MAX_RUN_LIVE=1 to allow a real provider request")
    asyncio.run(_check_live_turn())


async def _check_live_turn() -> None:
    if sys.platform != "darwin" and not os.environ.get("MAX_OPENCODE_GO_KEY", "").strip():
        pytest.skip("no OpenCode Go key configured")
    key = await Secrets.system().get("opencode-go", "MAX_OPENCODE_GO_KEY")
    if not key:
        pytest.skip("no OpenCode Go key configured")
    model = os.environ.get("MAX_OPENCODE_GO_MODEL") or "glm-5.3-flash"
    payload: dict[str, object] = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with only the word hello."}],
        "max_completion_tokens": 64,
    }
    async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
        events = [event async for event in stream_go(client, key, payload)]
    assert events and isinstance(events[-1], GoDone)
    assert "".join(event.text for event in events if isinstance(event, GoText)).strip()
