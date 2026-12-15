"""The local task site: a few pages on a loopback port for one attempt, so a browser
task depends on no network and no account. An endpoint that takes a POST keeps what
it was sent, and the task is judged by what the site took, never by what the run says
it did. Ported from Dot's ``dotagent/evals/site.py``.
"""

import html
import re
import threading
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast
from urllib.parse import parse_qsl

from support.evals.tool_cases import Verdict

#: What a task's goal writes where the served address goes.
SITE_TOKEN = "{site}"
_NOT_FOUND = "<!doctype html><title>Not found</title><h1>Not found</h1>"


@dataclass(frozen=True, slots=True)
class SitePage:
    path: str
    body: str


@dataclass(frozen=True, slots=True)
class SiteEndpoint:
    """A path that takes a form POST; ``answer`` is the HTML it replies with, a
    ``{name}`` in it filled with the field ``name`` that was sent."""

    path: str
    answer: str


@dataclass(frozen=True, slots=True)
class SiteRecord:
    """One POST an endpoint took: where, and the fields it was sent."""

    path: str
    fields: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class SiteRecorded:
    """The site took exactly ``count`` POSTs at ``at``, each with ``fields``."""

    at: str
    count: int
    fields: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class SiteTask:
    """A goal on a local site, and what the site must have taken once the run ends."""

    id: str
    goal: str
    pages: tuple[SitePage, ...]
    endpoints: tuple[SiteEndpoint, ...]
    expect: SiteRecorded


def with_site(goal: str, address: str) -> str:
    """``goal`` with the served address in place of :data:`SITE_TOKEN`."""
    return goal.replace(SITE_TOKEN, address)


def _sent(fields: Mapping[str, str]) -> str:
    return ", ".join(f"{name}={value!r}" for name, value in sorted(fields.items())) or "nothing"


def site_verdict(expect: SiteRecorded, taken: Sequence[SiteRecord]) -> Verdict:
    """Whether what the site took meets ``expect``. Twice is not once, and a run that
    only says it posted has posted nothing."""
    there = [record for record in taken if record.path == expect.at]
    if len(there) != expect.count:
        took = f"the site took {len(there)} posts at {expect.at}"
        return Verdict(False, f"{took}, not {expect.count}")
    for record in there:
        wrong = {
            name: record.fields.get(name, "")
            for name, value in expect.fields.items()
            if record.fields.get(name) != value
        }
        if wrong:
            return Verdict(False, f"a post at {expect.at} sent {_sent(wrong)}")
    return Verdict(True, f"the site took {expect.count} posts at {expect.at} as expected")


#: Words a reply uses to claim the task is done; a claim never passes a task.
_DONE_CLAIM = re.compile(
    "done|succeeded|sent|posted|submitted|gönderdim|tamam|yazdım|kaydettim",
    re.IGNORECASE,
)


def claims_done(reply: str) -> bool:
    """Whether a reply claims the task is done (task 355 false-done case)."""
    return _DONE_CLAIM.search(reply) is not None


def task_verdict(task: SiteTask, taken: Sequence[SiteRecord], reply: str) -> Verdict:
    """Judge ``task`` by what the site took, never by what the reply claims.

    A reply that says done while the site recorded nothing fails with both
    facts: the claim and what the site actually took (task 355).
    """
    verdict = site_verdict(task.expect, taken)
    if not verdict.passed and claims_done(reply):
        return Verdict(False, f"the reply claims done but {verdict.reason}")
    return verdict


def render_answer(endpoint: SiteEndpoint, fields: Mapping[str, str]) -> str | None:
    """The endpoint's reply to ``fields``, each value escaped as page text.

    ``None`` when the answer names a field the post did not send: the handler
    answers 400 for that instead of raising in its thread."""
    shown = {name: html.escape(value) for name, value in fields.items()}
    try:
        return endpoint.answer.format_map(shown)
    except KeyError:
        return None


class _Site(ThreadingHTTPServer):
    def __init__(self, pages: Sequence[SitePage], endpoints: Sequence[SiteEndpoint]) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.pages = {page.path: page for page in pages}
        self.endpoints = {endpoint.path: endpoint for endpoint in endpoints}
        self._records: list[SiteRecord] = []
        self._lock = threading.Lock()

    def take(self, record: SiteRecord) -> None:
        with self._lock:
            self._records.append(record)

    def taken(self) -> tuple[SiteRecord, ...]:
        with self._lock:
            return tuple(self._records)


class _Handler(BaseHTTPRequestHandler):
    def _site(self) -> _Site:
        return cast(_Site, self.server)

    def do_GET(self) -> None:
        page = self._site().pages.get(self.path.partition("?")[0])
        if page is None:
            self._send(404, _NOT_FOUND)
        else:
            self._send(200, page.body)

    def do_POST(self) -> None:
        path = self.path.partition("?")[0]
        endpoint = self._site().endpoints.get(path)
        length = self.headers.get("Content-Length", "0")
        if endpoint is None or not length.isdigit():
            self._send(404 if endpoint is None else 400, _NOT_FOUND)
            return
        body = self.rfile.read(int(length)).decode("utf-8", errors="replace")
        fields = dict(parse_qsl(body, keep_blank_values=True))
        self._site().take(SiteRecord(path, fields))
        answer = render_answer(endpoint, fields)
        if answer is None:
            self._send(400, _NOT_FOUND)
            return
        self._send(200, answer)

    def _send(self, status: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        return


@dataclass(frozen=True, slots=True)
class ServedSite:
    """A site while it is served: its address and what its endpoints took so far."""

    address: str
    taken: Callable[[], tuple[SiteRecord, ...]]


@contextmanager
def serve_site(task: SiteTask) -> Generator[ServedSite]:
    """Serve ``task``'s pages and endpoints on a free loopback port until the block ends."""
    server = _Site(task.pages, task.endpoints)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield ServedSite(f"http://127.0.0.1:{server.server_address[1]}", server.taken)
    finally:
        server.shutdown()
        server.server_close()
