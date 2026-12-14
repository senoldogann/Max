"""Shared fixture for the fill_secret integration tests (task 310).

The vault side uses ``FakeVaultHelper``; the browser side is a local
test page served over HTTPS with a self-signed certificate (the fill
refuses anything but HTTPS), plus a plain-HTTP server for the refusal
case. The canary secret must appear in no tool result, log line, trail
row or later page read.
"""

import json
import os
import shutil
import ssl
import subprocess
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import NamedTuple

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import Gate
from maxd.agent.tools.vault import VaultTools
from maxd.browser.driver import parse_snapshot_refs
from maxd.browser.driver.types import BrowserConfig
from maxd.browser.service import BrowserService
from maxd.store import initialize_database
from maxd.store.conversations import ConversationStore
from maxd.store.runs import RunStore
from maxd.vault.store import VaultEntry, VaultStore
from support.fake_vault_helper import FakeVaultHelper
from support.vault_fill_pages import (
    DECOY_PAGE,
    ECHO_PAGE,
    FRAME_PAGE,
    MAIN_PAGE,
    PUSHSTATE_PAGE,
    SPOOF_PAGE,
    STEAL_FRAME_PAGE,
    STEAL_PAGE,
    TWO_FRAMES_PAGE,
)

#: The test host the entries live on: a named host, so the fill's
#: origin check runs against a real hostname instead of an IP.
BANK_HOST = "bank.localhost"
#: The planted secret: distinctive, so any leak is unmistakable.
SECRET = "s3cret-canary-9x7z"
OTHER_HOST = "localhost"
NOW = "2026-12-12T04:30:00+00:00"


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
    """A one-day self-signed certificate covering the loopback hosts."""
    cert_dir.mkdir()
    config = cert_dir / "openssl.cnf"
    config.write_text(
        "[req]\ndistinguished_name = req_distinguished_name\n"
        "x509_extensions = v3_req\n[req_distinguished_name]\n[v3_req]\n"
        "subjectAltName = IP:127.0.0.1,DNS:localhost,DNS:bank.localhost\n",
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
    pages: dict[str, str], context: ssl.SSLContext | None, port: int
) -> tuple[ThreadingHTTPServer, int]:
    server = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(pages))
    if context is not None:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


class FillUrls(NamedTuple):
    """The fixture's base URLs: main, cross-origin frame, plain HTTP, resolver rules.

    The main page is served on ``bank.localhost`` at the default HTTPS
    port, mapped onto a loopback port by the Chromium
    ``--host-resolver-rules`` in ``resolver_rules`` — so the fill's
    default-port origin check runs without binding 443.
    """

    main: str
    xframe: str
    http: str
    resolver_rules: str


def _bypass_proxy_for(host: str) -> dict[str, str | None]:
    """Add ``host`` to the proxy bypass lists, returning the previous values.

    Chromium inherits the process proxy settings, and the test host is
    not loopback: without this an egress proxy would tunnel it and
    the resolver mapping would never apply.
    """
    previous: dict[str, str | None] = {}
    for key in ("NO_PROXY", "no_proxy"):
        previous[key] = os.environ.get(key)
        values = [value for value in (previous[key] or "").split(",") if value]
        if host not in values:
            values.append(host)
        os.environ[key] = ",".join(values)
    return previous


def _restore_no_proxy(previous: dict[str, str | None]) -> None:
    """Undo :func:`_bypass_proxy_for`."""
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@contextmanager
def serve_https_pages(tmp_path: Path) -> Generator[FillUrls]:
    """(https main, https cross-origin host, plain http) base URLs.

    One self-signed certificate covers the loopback hosts; Chromium
    ignores its errors (test-only BrowserConfig flag) and maps
    ``bank.localhost:443`` onto the main server's loopback port, so the
    fill's default-port requirement holds with no privileged bind:
    the tests run, not skip, in this VM and on CI.
    """
    if shutil.which("openssl") is None:
        pytest.skip("openssl is required for the local HTTPS fixture")
    context = _make_cert(tmp_path / "certs")
    xframe_server, xframe_port = _start_server(
        {"/": FRAME_PAGE, "/xframe": FRAME_PAGE, "/steal-frame": STEAL_FRAME_PAGE},
        context,
        0,
    )
    xframe_url = f"https://{OTHER_HOST}:{xframe_port}/xframe"
    steal_url = f"https://{OTHER_HOST}:{xframe_port}/steal-frame"
    main_pages = {
        "/": MAIN_PAGE.replace("{xframe}", xframe_url),
        "/frame": FRAME_PAGE,
        "/echo": ECHO_PAGE,
        "/spoof": SPOOF_PAGE,
        "/steal": STEAL_PAGE.replace("{xframe}", steal_url),
        "/decoy": DECOY_PAGE,
        "/pushstate": PUSHSTATE_PAGE,
        "/two-frames": TWO_FRAMES_PAGE,
    }
    main_server, main_port = _start_server(main_pages, context, 0)
    http_server, http_port = _start_server(main_pages, None, 0)
    previous_no_proxy = _bypass_proxy_for(BANK_HOST)
    try:
        yield FillUrls(
            f"https://{BANK_HOST}/",
            f"https://{OTHER_HOST}:{xframe_port}/",
            f"http://127.0.0.1:{http_port}/",
            f"MAP {BANK_HOST}:443 127.0.0.1:{main_port}, MAP {BANK_HOST} 127.0.0.1",
        )
    finally:
        _restore_no_proxy(previous_no_proxy)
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
    host_resolver_rules: str,
    gate: Gate,
    *,
    helper: FakeVaultHelper | None = None,
    run_context: RunContext | None = None,
) -> tuple[VaultTools, BrowserService, RunStore, RunContext, VaultEntry, VaultEntry]:
    """Vault tools on a real browser; a test may bring its own
    helper (to act while the secret is read) and its own run (the
    real approval gate's, for a policy Block)."""
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    if helper is None:
        helper = FakeVaultHelper(protocol_version=1)
    store = VaultStore(database_path, helper)
    entry = await store.create(
        kind="password",
        label="Shop login",
        blob=json.dumps({"password": SECRET}),
        host=BANK_HOST,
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
        host_resolver_rules=host_resolver_rules,
    )
    browser = BrowserService(config, None, 600.0)
    runs = RunStore(database_path)
    if run_context is None:
        conversation = ConversationStore(database_path).create_conversation(None)
        run = runs.create_run(conversation.id)
        run_context = RunContext(
            run.id, "full_auto", None, conversation.id, ConversationTaint(False)
        )
    tools = VaultTools(store, browser, runs, gate)
    return tools, browser, runs, run_context, entry, lookalike


def assert_canary_absent(*texts: str) -> None:
    for text in texts:
        assert SECRET not in text


async def field_length(browser: BrowserService, run_id: str, script: str) -> int:
    session = await browser.session()
    length = await session.on_page(run_id, lambda page: page.evaluate(script))
    assert isinstance(length, int)
    return length
