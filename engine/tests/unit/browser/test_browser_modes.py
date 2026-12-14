"""Unit tests: browser modes, attach endpoint reading, pool (task 554).

Ported with Dot's attach.py/modes.py/pool.py at c72dfdb3e. The attach path
is proven against a fake DevToolsActivePort file and a listening socket;
attaching to a real owner's Chrome is a live check on the owner's Mac.
"""

import asyncio
import json
import os
import socket
from pathlib import Path
from typing import cast

import pytest

from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.driver.attach import (
    AttachError,
    endpoint_url,
    inspect_chrome,
    parse_port_file,
    read_debug_endpoint,
    redact_endpoint,
)
from maxd.browser.modes import BrowserMode, ModeStore, parse_mode
from maxd.browser.pool import SessionFactory, SessionPool
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService


def _fake_chrome_dir(tmp_path: Path, port: int) -> Path:
    """A data directory that looks like a running Chrome with debugging on."""
    data_dir = tmp_path / "Chrome"
    data_dir.mkdir()
    (data_dir / "SingletonLock").symlink_to(f"host-{os.getpid()}")
    (data_dir / "DevToolsActivePort").write_text(
        f"{port}\n/devtools/browser/secret-path\n", encoding="utf-8"
    )
    return data_dir


def test_parse_port_file_reads_port_and_path() -> None:
    endpoint = parse_port_file("9222\n/devtools/browser/abc\n", Path("DevToolsActivePort"))
    assert endpoint.port == 9222
    assert endpoint_url(endpoint) == "ws://127.0.0.1:9222/devtools/browser/abc"
    # The path is a capability: it stays out of repr and redacted errors.
    assert "abc" not in repr(endpoint)
    assert redact_endpoint("failed ws://127.0.0.1:9222/devtools/browser/abc end") == (
        "failed ws://127.0.0.1:9222/devtools/browser/<redacted> end"
    )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "9222\n",
        "nope\n/devtools/browser/abc\n",
        "0\n/devtools/browser/abc\n",
        "9222\n/other/abc\n",
        "9222\n/devtools/browser/\n",
    ],
)
def test_parse_port_file_refuses_a_broken_file(text: str) -> None:
    with pytest.raises(AttachError):
        parse_port_file(text, Path("DevToolsActivePort"))


def test_read_debug_endpoint_from_a_fake_port_file(tmp_path: Path) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = cast(tuple[str, int], listener.getsockname())[1]
        data_dir = _fake_chrome_dir(tmp_path, port)
        endpoint = read_debug_endpoint(data_dir)
        assert endpoint.port == port
        state = inspect_chrome(data_dir)
        assert (state.running, state.remote_debugging, state.port) == (True, True, port)


def test_attach_refuses_when_chrome_is_not_running(tmp_path: Path) -> None:
    with pytest.raises(AttachError, match="Chrome is not running"):
        read_debug_endpoint(tmp_path)
    state = inspect_chrome(tmp_path)
    assert (state.running, state.remote_debugging, state.port) == (False, False, None)


def test_attach_refuses_a_stale_port_file(tmp_path: Path) -> None:
    # Chrome running (the lock names this process) but nothing listens on
    # the named port: remote debugging is off, and the error says how.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = cast(tuple[str, int], probe.getsockname())[1]
    data_dir = _fake_chrome_dir(tmp_path, port)
    with pytest.raises(AttachError, match="does not allow remote debugging"):
        read_debug_endpoint(data_dir)
    assert inspect_chrome(data_dir).remote_debugging is False


def test_mode_store_round_trips_and_defaults(tmp_path: Path) -> None:
    store = ModeStore.in_data_dir(tmp_path)
    assert store.read() == "own"
    store.write("owner")
    assert store.read() == "owner"
    assert json.loads(store.path.read_text(encoding="utf-8")) == {"mode": "owner"}
    store.path.write_text("not json", encoding="utf-8")
    assert store.read() == "own"
    store.path.write_text(json.dumps({"mode": "sideways"}), encoding="utf-8")
    assert store.read() == "own"
    assert parse_mode("owner") == "owner"
    assert parse_mode("sideways") is None


class _FakeSession:
    def __init__(self, mode: BrowserMode) -> None:
        self.mode = mode
        self.started = False
        self.closed = False
        self.closed_pages: list[str] = []

    def generation(self, run_id: str) -> int:
        return 0

    def has_page(self, run_id: str) -> bool:
        return False

    async def start(self) -> None:
        self.started = True

    async def close_page(self, run_id: str) -> None:
        self.closed_pages.append(run_id)

    async def close(self) -> None:
        self.closed = True


def _fake_factory(made: list[_FakeSession]) -> SessionFactory:
    def factory(mode: BrowserMode) -> ChromeSession:
        session = _FakeSession(mode)
        made.append(session)
        return cast(ChromeSession, session)

    return factory


def test_pool_makes_one_session_per_mode_on_first_use() -> None:
    made: list[_FakeSession] = []
    pool = SessionPool(_fake_factory(made))
    assert pool.made() == ()
    own = pool.session_for("own")
    assert pool.session_for("own") is own
    owner = pool.session_for("owner")
    assert owner is not own
    assert [session.mode for session in made] == ["own", "owner"]
    asyncio.run(pool.close())
    assert all(session.closed for session in made)
    assert pool.made() == ()


def _service(tmp_path: Path, made: list[_FakeSession]) -> BrowserService:
    config = BrowserConfig(profile_dir=tmp_path / "chrome-profile", runs_dir=tmp_path / "runs")
    return BrowserService(
        config,
        None,
        HANDOFF_KEEP_SECONDS,
        mode_store=ModeStore.in_data_dir(tmp_path),
        session_factory=_fake_factory(made),
    )


def test_switching_mode_persists_and_needs_no_restart(tmp_path: Path) -> None:
    made: list[_FakeSession] = []
    service = _service(tmp_path, made)

    async def run() -> None:
        assert service.mode == "own"
        first_view = service.view("run-a")
        assert await service.set_mode("owner") == "owner"
        # The owner's session was attached (started) at the switch, and the
        # choice is on disk for the next start.
        assert ModeStore.in_data_dir(tmp_path).read() == "owner"
        owner = next(session for session in made if session.mode == "owner")
        assert owner.started
        # A run already at work keeps its view; a new run gets the owner's.
        assert service.view("run-a") is first_view
        assert service.view("run-b") is not first_view
        assert await service.set_mode("own") == "own"
        assert ModeStore.in_data_dir(tmp_path).read() == "own"
        await service.close()

    asyncio.run(run())
    assert all(session.closed for session in made)


def test_switch_to_owner_fails_cleanly_when_chrome_is_closed(tmp_path: Path) -> None:
    config = BrowserConfig(
        profile_dir=tmp_path / "chrome-profile",
        runs_dir=tmp_path / "runs",
        owner_chrome_dir=tmp_path / "no-chrome-here",
    )
    service = BrowserService(
        config, None, HANDOFF_KEEP_SECONDS, mode_store=ModeStore.in_data_dir(tmp_path)
    )

    async def run() -> None:
        with pytest.raises(AttachError, match="Chrome is not running"):
            await service.set_mode("owner")
        # The mode and the saved choice are unchanged.
        assert service.mode == "own"
        assert ModeStore.in_data_dir(tmp_path).read() == "own"
        await service.close()

    asyncio.run(run())
