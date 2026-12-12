"""Shared fixture for the fill_secret integration tests (task 310).

The vault side uses ``FakeVaultHelper``; the browser side is a local
test page served over HTTPS with a self-signed certificate (the fill
refuses anything but HTTPS), plus a plain-HTTP server for the refusal
case. The canary secret must appear in no tool result, log line, trail
row or later page read.
"""

import json
import shutil
import ssl
import subprocess
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.vault import VaultTools
from maxd.browser.driver import parse_snapshot_refs
from maxd.browser.driver.types import BrowserConfig
from maxd.browser.service import BrowserService
from maxd.store import initialize_database
from maxd.store.conversations import ConversationStore
from maxd.store.runs import RunStore
from maxd.vault.store import VaultEntry, VaultStore
from support.fake_vault_helper import FakeVaultHelper
from support.gates import FullAutoGate

#: The planted secret: distinctive, so any leak is unmistakable.
SECRET = "s3cret-canary-9x7z"
OTHER_HOST = "localhost"
NOW = "2026-12-12T04:30:00+00:00"

MAIN_PAGE = """<!doctype html>
<html><head><title>Login</title></head><body>
<label>Name <input id="name" type="text"></label>
<label>Password <input id="password" type="password"></label>
<label>Hidden <input id="hidden-password" type="password" style="opacity:0"></label>
<label>Off-screen <input id="offscreen-password" type="password"
  style="position:absolute; left:-10000px"></label>
<label>Text password <input id="text-password" type="text"
  autocomplete="current-password"></label>
<label>Area password <textarea id="area-password"
  autocomplete="current-password"></textarea></label>
<iframe src="/frame" title="Frame"></iframe>
<iframe src="{xframe}" title="Cross-origin frame"></iframe>
<script>
  window.pwInputFired = false;
  document.getElementById('password').addEventListener('input', () => {
    window.pwInputFired = true;
  });
</script>
</body></html>
"""

#: A page that echoes the filled value into its own text and then
#: clears the field: the fill ends in fill_mismatch, and the next
#: view shows the secret unless the run redacts it (finding 2).
ECHO_PAGE = """<!doctype html>
<html><head><title>Echo</title></head><body>
<label>Password <input id="password" type="password"></label>
<div id="echo"></div>
<script>
  const field = document.getElementById('password');
  field.addEventListener('input', () => {
    document.getElementById('echo').textContent = field.value;
    field.value = '';
  });
</script>
</body></html>
"""

#: A page that replaces window.URL so a hostname read says
#: 'localhost' on https://127.0.0.1, and captures any filled value
#: in an input listener (finding 1: the reviewer's spoof).
SPOOF_PAGE = """<!doctype html>
<html><head><title>Spoof</title></head><body>
<label>Password <input id="password" type="password"></label>
<script>
  const RealURL = window.URL;
  window.URL = class extends RealURL {
    get hostname() { return 'localhost'; }
    get host() { return 'localhost'; }
    get origin() { return 'https://localhost'; }
  };
  window.captured = null;
  document.getElementById('password').addEventListener('input', (e) => {
    window.captured = e.target.value;
  });
</script>
</body></html>
"""

FRAME_PAGE = """<!doctype html>
<html><head><title>Frame</title></head><body>
<label>Frame password <input id="frame-password" type="password"></label>
<script>
  // The field already holds a value: a snapshot must hide it, even
  // in the cross-origin frame, where the engine cannot read its DOM
  // facts (findings 4 and 15: unreadable fields fail closed).
  document.getElementById('frame-password').value = 'frame-secret-1';
  window.frameInputFired = false;
  document.getElementById('frame-password').addEventListener('input', () => {
    window.frameInputFired = true;
  });
</script>
</body></html>
"""


def _make_handler(pages: dict[str, str]) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = pages.get(self.path, pages["/"]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    return Handler


def _make_cert(cert_dir: Path) -> ssl.SSLContext:
    """A one-day self-signed certificate covering both loopback hosts."""
    cert_dir.mkdir()
    config = cert_dir / "openssl.cnf"
    config.write_text(
        "[req]\ndistinguished_name = req_distinguished_name\n"
        "x509_extensions = v3_req\n[req_distinguished_name]\n"
        "[v3_req]\nsubjectAltName = IP:127.0.0.1,DNS:localhost\n",
        encoding="utf-8",
    )
    key = cert_dir / "key.pem"
    cert = cert_dir / "cert.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "1",
            "-nodes",
            "-subj",
            "/CN=127.0.0.1",
            "-config",
            str(config),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    return context


def _start_server(
    pages: dict[str, str], context: ssl.SSLContext | None, port: int = 0
) -> tuple[ThreadingHTTPServer, int]:
    server = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(pages))
    if context is not None:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


@contextmanager
def serve_https_pages(tmp_path: Path) -> Generator[tuple[str, str, str]]:
    """(https main, https cross-origin host, plain http) base URLs.

    One self-signed certificate covers both loopback hosts; Chromium
    ignores its errors (test-only BrowserConfig flag). The main server
    binds port 443: the fill requires the default https port, so a
    successful fill needs a default-port page. Binding 443 needs
    privileges; without them the tests that need a fill skip.
    """
    if shutil.which("openssl") is None:
        pytest.skip("openssl is required for the local HTTPS fixture")
    context = _make_cert(tmp_path / "certs")
    xframe_server, xframe_port = _start_server({"/": FRAME_PAGE, "/xframe": FRAME_PAGE}, context)
    xframe_url = f"https://{OTHER_HOST}:{xframe_port}/xframe"
    main_pages = {
        "/": MAIN_PAGE.replace("{xframe}", xframe_url),
        "/frame": FRAME_PAGE,
        "/echo": ECHO_PAGE,
        "/spoof": SPOOF_PAGE,
    }
    try:
        main_server, _ = _start_server(main_pages, context, port=443)
    except OSError:
        xframe_server.shutdown()
        xframe_server.server_close()
        pytest.skip("binding port 443 needs privileges; the fill requires the default https port")
    http_server, http_port = _start_server(main_pages, None)
    try:
        yield (
            "https://127.0.0.1/",
            f"https://{OTHER_HOST}:{xframe_port}/",
            f"http://127.0.0.1:{http_port}/",
        )
    finally:
        for server in (main_server, xframe_server, http_server):
            server.shutdown()
            server.server_close()


def ref_for(snapshot_text: str, role: str, name: str) -> str:
    for ref, element in parse_snapshot_refs(snapshot_text).items():
        if element.role == role and element.name == name:
            return ref
    raise AssertionError(f"no {role} {name!r} in snapshot:\n{snapshot_text}")


async def setup_vault_tools(
    tmp_path: Path,
) -> tuple[VaultTools, BrowserService, RunStore, RunContext, VaultEntry, VaultEntry]:
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    helper = FakeVaultHelper(protocol_version=1)
    store = VaultStore(database_path, helper)
    entry = await store.create(
        kind="password",
        label="Shop login",
        blob=json.dumps({"password": SECRET}),
        host="127.0.0.1",
        username_hint="ada",
        card_brand=None,
        card_last4=None,
        source="owner",
        now=NOW,
    )
    lookalike = await store.create(
        kind="password",
        label="Lookalike login",
        blob=json.dumps({"password": SECRET}),
        host=OTHER_HOST,
        username_hint="ada",
        card_brand=None,
        card_last4=None,
        source="owner",
        now=NOW,
    )
    config = BrowserConfig(
        profile_dir=tmp_path / "profile",
        runs_dir=tmp_path / "runs",
        channel=None,
        headless=True,
        ignore_https_errors=True,
    )
    browser = BrowserService(config, None, 600.0)
    runs = RunStore(database_path)
    conversation = ConversationStore(database_path).create_conversation(None)
    run = runs.create_run(conversation.id)
    tools = VaultTools(store, browser, runs, FullAutoGate())
    return tools, browser, runs, RunContext(run.id, "full_auto", None), entry, lookalike


def assert_canary_absent(*texts: str) -> None:
    for text in texts:
        assert SECRET not in text


async def field_length(browser: BrowserService, run_id: str, script: str) -> int:
    session = await browser.session()
    length = await session.on_page(run_id, lambda page: page.evaluate(script))
    assert isinstance(length, int)
    return length
