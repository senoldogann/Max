"""Nested-frame test pages for the card fill's processor-frame check (task 311).

Three HTTPS origins, all served locally: the merchant (``bank.localhost``),
a fixed payment processor (``js.stripe.com``) and a foreign site
(``evil.localhost``). Chromium maps each default-port host onto its own
loopback server, so the fill's https, host and default-port checks run as
they do in production.
"""

import shutil
from collections.abc import Generator
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import NamedTuple

import pytest

from support.vault_fill_fixture import (
    BANK_HOST,
    _bypass_proxy_for,  # pyright: ignore[reportPrivateUsage]
    _make_cert,  # pyright: ignore[reportPrivateUsage]
    _restore_no_proxy,  # pyright: ignore[reportPrivateUsage]
    _start_server,  # pyright: ignore[reportPrivateUsage]
)

PROCESSOR_HOST = "js.stripe.com"
FOREIGN_HOST = "evil.localhost"

_CARD_FIELD = '<label>Card number <input type="text" autocomplete="cc-number"></label>'


def _page(body: str) -> str:
    head = "<head><meta charset=utf-8><title>Card</title></head>"
    return f"<!doctype html><html>{head}<body>{body}</body></html>"


#: The merchant's pages: the processor frame directly under the top page,
#: the processor frame inside a foreign frame, and a foreign card frame.
MERCHANT_PAGES: dict[str, str] = {
    "/": _page(""),
    "/direct": _page(
        f'<p>Total €12.00</p><iframe src="https://{PROCESSOR_HOST}/card" title="Card"></iframe>'
    ),
    "/nested": _page(f'<iframe src="https://{FOREIGN_HOST}/relay" title="Relay"></iframe>'),
    "/foreign": _page(f'<iframe src="https://{FOREIGN_HOST}/card" title="Card"></iframe>'),
}
PROCESSOR_PAGES: dict[str, str] = {"/": _page(""), "/card": _page(_CARD_FIELD)}
FOREIGN_PAGES: dict[str, str] = {
    "/": _page(""),
    "/relay": _page(f'<iframe src="https://{PROCESSOR_HOST}/card" title="Card"></iframe>'),
    "/card": _page(_CARD_FIELD),
}


class CardFrameUrls(NamedTuple):
    """The merchant's base URL and the Chromium resolver rules for all three hosts."""

    merchant: str
    resolver_rules: str


@contextmanager
def serve_card_frame_pages(tmp_path: Path) -> Generator[CardFrameUrls]:
    """Serve the merchant, processor and foreign origins until the block ends."""
    if shutil.which("openssl") is None:
        pytest.skip("openssl is required for the local HTTPS fixture")
    context = _make_cert(tmp_path / "certs")
    servers: list[ThreadingHTTPServer] = []
    ports: dict[str, int] = {}
    for host, pages in (
        (BANK_HOST, MERCHANT_PAGES),
        (PROCESSOR_HOST, PROCESSOR_PAGES),
        (FOREIGN_HOST, FOREIGN_PAGES),
    ):
        server, port = _start_server(pages, context, 0)
        servers.append(server)
        ports[host] = port
    previous: list[dict[str, str | None]] = [
        _bypass_proxy_for(host) for host in (BANK_HOST, PROCESSOR_HOST, FOREIGN_HOST)
    ]
    rules = ", ".join(f"MAP {host}:443 127.0.0.1:{port}" for host, port in ports.items())
    try:
        yield CardFrameUrls(f"https://{BANK_HOST}/", rules)
    finally:
        for saved in reversed(previous):
            _restore_no_proxy(saved)
        for server in servers:
            server.shutdown()
            server.server_close()


__all__ = ["FOREIGN_HOST", "PROCESSOR_HOST", "CardFrameUrls", "serve_card_frame_pages"]
