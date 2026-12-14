"""Shared browser and local page for the permission contract suite.

One Chromium per test module, with its profile outside every data
folder; one loopback page server whose hits tests can count, so a
blocked navigation proves it never reached the page.
"""

import threading
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

_PAGE = b"""<!doctype html>
<title>Contract fixture</title>
<h1>Contract fixture page</h1>
<button>Pay now</button>
<button>Send reply</button>
<button>Delete item</button>
<button>Refresh</button>
"""


class Page:
    """The local fixture page and how often it was fetched."""

    def __init__(self, url: str, hits: list[str]) -> None:
        self.url = url
        self.hits = hits


@pytest.fixture(scope="module")
def page() -> Generator[Page]:
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(_PAGE)))
            self.end_headers()
            self.wfile.write(_PAGE)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Page(f"http://127.0.0.1:{server.server_address[1]}/fixture", hits)
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="module")
def browser(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Where each environment puts its browser profile.

    The app lifespan closes its browser service at shutdown, as in
    production, so every environment builds its own service (Chromium
    launches only when a probe actually navigates) under this root,
    outside every data folder.
    """
    return tmp_path_factory.mktemp("contract-browser")
