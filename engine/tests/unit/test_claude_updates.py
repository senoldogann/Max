"""Task 619: version checks only, with bounded local and release probes."""

import asyncio
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from maxd.claude_updates import ClaudeUpdateStatus, check_claude_updates


class _Body(httpx.AsyncByteStream):
    def __init__(self, content: bytes) -> None:
        self.content = content

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.content


def _fake_cli(tmp_path: Path, code: str, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "fake-claude"
    _ = exe.write_text(
        f"#!{sys.executable}\nimport os, sys\n"
        "assert sys.argv[1:] == ['--version']\n"
        "assert 'ANTHROPIC_API_KEY' not in os.environ\n" + code
    )
    exe.chmod(0o700)
    monkeypatch.setenv("MAX_CLAUDE_PATH", str(exe))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-should-not-be-passed")


@pytest.mark.parametrize(
    ("release", "available"), [("2.10.0", True), ("2.9.9", False), ("2.8.9", False)]
)
def test_reports_installed_latest_and_numeric_comparison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, release: str, available: bool
) -> None:
    _fake_cli(tmp_path, "print('2.9.9 (Claude Code)')\n", monkeypatch)
    requests: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, stream=_Body(f'{{"tag_name":"v{release}"}}'.encode()))

    result = asyncio.run(check_claude_updates(httpx.MockTransport(answer)))
    assert result == ClaudeUpdateStatus("2.9.9", release, available)
    [request] = requests
    assert request.method == "GET"
    assert request.url == "https://api.github.com/repos/anthropics/claude-code/releases/latest"
    assert "authorization" not in request.headers
    assert "cookie" not in request.headers
    assert request.headers["accept-encoding"] == "identity"
    assert request.content == b""


@pytest.mark.parametrize("reason", ["http_302", "release_timeout"])
def test_failed_release_lookup_is_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    monkeypatch.setenv("MAX_CLAUDE_PATH", str(tmp_path / "not-installed"))
    hits = 0

    def answer(_: httpx.Request) -> httpx.Response:
        nonlocal hits
        hits += 1
        if reason == "release_timeout":
            raise httpx.ReadTimeout("raw failure details stay private")
        return httpx.Response(302, headers={"location": "https://example.invalid/"})

    result = asyncio.run(check_claude_updates(httpx.MockTransport(answer)))
    assert result == ClaudeUpdateStatus(None, None, None, "not_installed", reason)
    assert hits == 1


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("print('unrelated 2.9.9 and no real version')\n", "invalid_version"),
        ("print('2.9.9'); sys.exit(1)\n", "cli_failed"),
        ("print('x' * 100000)\n", "output_too_large"),
        ("import time; time.sleep(60)\n", "cli_timeout"),
    ],
)
def test_cli_failures_are_distinct(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str, reason: str
) -> None:
    _fake_cli(tmp_path, code, monkeypatch)
    if reason == "cli_timeout":
        monkeypatch.setattr("maxd.claude_updates._TIMEOUT", 0.5)
    result = asyncio.run(
        check_claude_updates(
            httpx.MockTransport(
                lambda _: httpx.Response(200, stream=_Body(b'{"tag_name":"v2.9.9"}'))
            )
        )
    )
    assert result == ClaudeUpdateStatus(None, "2.9.9", None, reason)


@pytest.mark.parametrize(
    ("stream", "reason"),
    [(b"{" * 200_000, "response_too_large"), (b'{"tag_name":"not-a-version"}', "invalid_version")],
)
def test_release_failures_leave_installed_version_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stream: bytes, reason: str
) -> None:
    _fake_cli(tmp_path, "print('2.9.9 (Claude Code)')\n", monkeypatch)
    result = asyncio.run(
        check_claude_updates(
            httpx.MockTransport(lambda _: httpx.Response(200, stream=_Body(stream)))
        )
    )
    assert result == ClaudeUpdateStatus("2.9.9", None, None, None, reason)
