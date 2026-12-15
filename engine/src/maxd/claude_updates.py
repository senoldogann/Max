"""Bounded read-only probes for the installed and published Claude Code versions."""

import asyncio
import json
import os
import re
import shutil
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import httpx

_LATEST_URL = "https://api.github.com/repos/anthropics/claude-code/releases/latest"
_TIMEOUT = 3.0
_CLI_BYTES = 4096
_HTTP_BYTES = 128 * 1024
_VERSION = r"([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})"
_CLI_VERSION = re.compile(_VERSION + r"(?: \(Claude Code\))?")
_RELEASE_TAG = re.compile(r"v?" + _VERSION)
type Version = tuple[int, int, int]
type Probe = tuple[Version, None] | tuple[None, str]


class ClaudeNotFoundError(RuntimeError):
    """The Claude Code CLI that the default provider runs is not installed."""


def claude_executable() -> Path:
    """Use MAX_CLAUDE_PATH when set (launchd uses a minimal PATH), else PATH."""
    configured = os.environ.get("MAX_CLAUDE_PATH")
    found = configured or shutil.which("claude")
    if found is None or not Path(found).is_file():
        raise ClaudeNotFoundError(
            "Claude Code is not installed or not on PATH; install it, sign in with "
            "`claude`, or set MAX_CLAUDE_PATH to the executable"
            + (f" (MAX_CLAUDE_PATH={configured})" if configured else "")
        )
    return Path(found)


@dataclass(frozen=True, slots=True)
class ClaudeUpdateStatus:
    installed: str | None
    latest: str | None
    update_available: bool | None
    installed_error: str | None = None
    latest_error: str | None = None


def _version(pattern: re.Pattern[str], text: str) -> Probe:
    match = pattern.fullmatch(text)
    if match is None:
        return None, "invalid_version"
    return (int(match[1]), int(match[2]), int(match[3])), None


def _format(version: Version | None) -> str | None:
    return None if version is None else ".".join(str(part) for part in version)


async def _read_version(process: asyncio.subprocess.Process) -> Probe:
    pipe = process.stdout
    if pipe is None:
        return None, "cli_failed"
    try:
        _ = await pipe.readexactly(_CLI_BYTES + 1)
        return None, "output_too_large"
    except asyncio.IncompleteReadError as eof:
        output = eof.partial
    if await process.wait() != 0:
        return None, "cli_failed"
    try:
        return _version(_CLI_VERSION, output.decode("utf-8").strip())
    except UnicodeError:
        return None, "invalid_version"


async def _installed() -> Probe:
    try:
        executable = claude_executable()
    except ClaudeNotFoundError:
        return None, "not_installed"
    process: asyncio.subprocess.Process | None = None
    try:
        async with asyncio.timeout(_TIMEOUT):
            env = {key: os.environ[key] for key in ("HOME", "PATH") if key in os.environ}
            process = await asyncio.create_subprocess_exec(
                str(executable.absolute()),
                "--version",
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=_CLI_BYTES,
            )
            return await _read_version(process)
    except TimeoutError:
        return None, "cli_timeout"
    except OSError:
        return None, "cli_unavailable"
    finally:
        if process is not None and process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            with suppress(TimeoutError):
                await asyncio.wait_for(process.wait(), 0.25)


def _published_tag(raw: bytearray) -> Probe:
    try:
        decoded: object = json.loads(raw)
    except (ValueError, RecursionError):
        return None, "invalid_release"
    fields = cast(dict[str, object], decoded) if isinstance(decoded, dict) else {}
    tag = fields.get("tag_name")
    return _version(_RELEASE_TAG, tag) if isinstance(tag, str) else (None, "invalid_release")


async def _latest(client: httpx.AsyncClient) -> Probe:
    try:
        async with (
            asyncio.timeout(_TIMEOUT),
            client.stream(
                "GET",
                _LATEST_URL,
                follow_redirects=False,
                timeout=_TIMEOUT,
                headers={"Accept": "application/vnd.github+json", "Accept-Encoding": "identity"},
            ) as response,
        ):
            if response.status_code != 200:
                return None, f"http_{response.status_code}"
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                return None, "unsupported_encoding"
            raw = bytearray()
            async for chunk in response.aiter_raw(chunk_size=4096):
                if len(raw) + len(chunk) > _HTTP_BYTES:
                    return None, "response_too_large"
                raw.extend(chunk)
    except (TimeoutError, httpx.TimeoutException):
        return None, "release_timeout"
    except httpx.HTTPError:
        return None, "release_unavailable"
    return _published_tag(raw)


async def check_claude_updates(
    transport: httpx.AsyncBaseTransport | None = None,
) -> ClaudeUpdateStatus:
    """Use one direct local command and one public metadata GET, without retries."""
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        (installed, installed_error), (latest, latest_error) = await asyncio.gather(
            _installed(), _latest(client)
        )
    available = None if installed is None or latest is None else installed < latest
    return ClaudeUpdateStatus(
        _format(installed), _format(latest), available, installed_error, latest_error
    )
