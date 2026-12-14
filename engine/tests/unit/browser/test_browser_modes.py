"""Unit tests: browser modes, attach endpoint reading, pool (task 554).

Ported with Dot's attach.py/modes.py/pool.py at c72dfdb3e. The attach path
is proven against a fake DevToolsActivePort file whose lock pid really
listens on the named port (this test process); attaching to a real
owner's Chrome is a live check on the owner's Mac. The identity checks
(the lock's pid is Chrome for the data directory, and that same pid
listens on the port) are the task 554 review fixes: a stale lock or a
reused port must never see the secret endpoint path, and no HTTP probe
is sent, because the owner's Chrome answers ``/json/version`` with 404
when remote debugging came from ``chrome://inspect`` (task 554 round 2).
"""

import asyncio
import json
import os
import socket
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

import pytest

from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.driver import attach as attach_module
from maxd.browser.driver.attach import (
    AttachError,
    endpoint_url,
    inspect_chrome,
    is_chrome_for,
    is_loopback_listener,
    parse_lsof_listen,
    parse_port_file,
    read_debug_endpoint,
    redact_endpoint,
)
from maxd.browser.modes import BrowserMode, ModeStore, parse_mode
from maxd.browser.pool import SessionFactory, SessionPool
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService


def _fake_chrome_dir(tmp_path: Path, port: int, pid: int | None = None) -> Path:
    """A data directory that looks like a running Chrome with debugging on."""
    data_dir = tmp_path / "Chrome"
    data_dir.mkdir()
    (data_dir / "SingletonLock").symlink_to(f"host-{os.getpid() if pid is None else pid}")
    (data_dir / "DevToolsActivePort").write_text(
        f"{port}\n/devtools/browser/secret-path\n", encoding="utf-8"
    )
    return data_dir


@contextmanager
def _fake_version_server(
    body: Callable[[int], dict[str, object]] | None, seen: list[str], status: int = 200
) -> Generator[int]:
    """A loopback listener answering ``/json/version`` with ``body`` (task 554).

    ``seen`` collects every request path, so a test can prove no HTTP
    probe (and never the secret endpoint path) was sent to the listener.
    The listener runs in this process, so the lock pid naming this
    process really is the process listening on the port.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            answer = body(server.server_address[1]) if body is not None else None
            payload = b"not chrome" if answer is None else json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield cast(tuple[str, int], server.server_address)[1]
    finally:
        server.shutdown()
        server.server_close()


def _chrome_command(data_dir: Path) -> str:
    return (
        f"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --user-data-dir={data_dir}"
    )


def _holder(data_dir: Path) -> Callable[[int], str]:
    """A fake ``_process_command``: the lock's pid is Chrome on ``data_dir``."""
    return lambda pid: _chrome_command(data_dir)


def _version_body(port: int, path: str = "/devtools/browser/secret-path") -> dict[str, object]:
    return {
        "Browser": "Chrome/144.0.0.0",
        "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}{path}",
    }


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


def test_read_debug_endpoint_from_a_fake_port_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 554 round 2, found on the owner's Mac: Chrome 158 with remote
    debugging switched on at chrome://inspect answers /json/version and
    /json/list with 404, so an HTTP identity probe always refused owner
    mode. The lock pid listening on the port is the identity instead,
    and no HTTP request is sent at all."""
    seen: list[str] = []
    data_dir = tmp_path / "Chrome"
    monkeypatch.setattr(attach_module, "_process_command", _holder(data_dir))
    with _fake_version_server(lambda port: _version_body(port), seen, status=404) as port:
        _fake_chrome_dir(tmp_path, port)
        endpoint = read_debug_endpoint(data_dir)
        assert endpoint.port == port
        state = inspect_chrome(data_dir)
        assert (state.running, state.remote_debugging, state.port) == (True, True, port)
    assert seen == []


def test_attach_refuses_when_chrome_is_not_running(tmp_path: Path) -> None:
    with pytest.raises(AttachError, match="Chrome is not running"):
        read_debug_endpoint(tmp_path)
    state = inspect_chrome(tmp_path)
    assert (state.running, state.remote_debugging, state.port) == (False, False, None)


def test_attach_refuses_a_stale_port_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Chrome running but nothing listens on the named port: remote
    # debugging is off, and the error says how.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = cast(tuple[str, int], probe.getsockname())[1]
    data_dir = _fake_chrome_dir(tmp_path, port)
    monkeypatch.setattr(attach_module, "_process_command", _holder(data_dir))
    with pytest.raises(AttachError, match="does not allow remote debugging"):
        read_debug_endpoint(data_dir)
    assert inspect_chrome(data_dir).remote_debugging is False


def test_attach_refuses_a_reused_lock_pid(tmp_path: Path) -> None:
    """Task 554 review: a stale SingletonLock whose pid was reused by a
    non-Chrome process must not be treated as the owner's Chrome, even
    with a listener on the port file's port. The lock here names this
    test process, which is not Chrome."""
    seen: list[str] = []
    with _fake_version_server(lambda port: _version_body(port), seen) as port:
        data_dir = _fake_chrome_dir(tmp_path, port)
        with pytest.raises(AttachError, match="Chrome is not running"):
            read_debug_endpoint(data_dir)
        assert inspect_chrome(data_dir).running is False
    assert seen == []


def test_attach_refuses_chrome_for_another_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 554 review: the lock's pid is Chrome, but for another data
    directory, so its port file is not this Chrome's to trust."""
    seen: list[str] = []
    with _fake_version_server(lambda port: _version_body(port), seen) as port:
        data_dir = _fake_chrome_dir(tmp_path, port)
        monkeypatch.setattr(
            attach_module,
            "_process_command",
            _holder(tmp_path / "OtherChrome"),
        )
        with pytest.raises(AttachError, match="Chrome is not running"):
            read_debug_endpoint(data_dir)
    assert seen == []


def test_attach_refuses_a_port_listened_on_by_another_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 554 review: a reused port is refused even when the listener
    answers /json/version exactly like the port file's Chrome, because
    the process listening on it is not the lock's pid (here the listener
    is this test process and the lock names pid 1). No HTTP probe is
    sent, so the secret endpoint path never reaches the listener."""
    seen: list[str] = []
    data_dir = tmp_path / "Chrome"
    monkeypatch.setattr(attach_module, "_process_command", _holder(data_dir))
    with _fake_version_server(lambda port: _version_body(port), seen) as port:
        _fake_chrome_dir(tmp_path, port, pid=1)
        with pytest.raises(AttachError, match="does not allow remote debugging"):
            read_debug_endpoint(data_dir)
        assert inspect_chrome(data_dir).remote_debugging is False
    assert seen == []


def test_loopback_listener_decision_reads_lsof_addresses() -> None:
    """Task 554 round 2: only the lock pid's own loopback listener on
    the port file's port counts; another interface or port does not."""
    assert parse_lsof_listen("p123\nf10\nn127.0.0.1:9222\n") == ("127.0.0.1:9222",)
    assert parse_lsof_listen("") == ()
    assert is_loopback_listener(("127.0.0.1:9222",), 9222)
    assert is_loopback_listener(("*:9222",), 9222)
    assert not is_loopback_listener(("192.168.1.5:9222",), 9222)
    assert not is_loopback_listener(("[::1]:9222",), 9222)
    assert not is_loopback_listener(("127.0.0.1:9223",), 9222)
    assert not is_loopback_listener((), 9222)


def test_is_chrome_for_reads_the_command_line(tmp_path: Path) -> None:
    """Task 554 review: Finder-launched Chrome has no data-dir switch and
    counts only for the default directory; helpers never count."""
    from maxd.browser.modes import default_owner_chrome_dir

    plain = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    assert is_chrome_for(plain, default_owner_chrome_dir(Path.home()))
    assert not is_chrome_for(plain, tmp_path)
    assert is_chrome_for(_chrome_command(tmp_path), tmp_path)
    assert not is_chrome_for(_chrome_command(tmp_path) + " --type=renderer", tmp_path)
    assert not is_chrome_for("/usr/bin/python3 -m http.server", tmp_path)
    assert not is_chrome_for(None, tmp_path)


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
        self.starts = 0
        self.closed = False
        self.closed_pages: list[str] = []

    def generation(self, run_id: str) -> int:
        return 0

    def has_page(self, run_id: str) -> bool:
        return False

    async def start(self) -> None:
        self.started = True
        self.starts += 1

    def active_run(self) -> str | None:
        return None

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
