"""The writer-versus-erase race the privacy erase tests share (review-386).

A writer pauses between its read and its write, the erase runs through the
real route on its own thread, then the writer is released.
"""

import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.ideas.store import IdeaStore
from maxd.providers.base import Provider
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.local_token import ensure_local_token
from support.waits import HANG_GUARD_SECONDS


class Race:
    """One paused writer, one erase on its own thread, and what each did."""

    def __init__(self) -> None:
        self.paused = threading.Event()
        self.release = threading.Event()
        self.settled = threading.Event()
        self.writer: int | None = None
        self.erased: list[httpx.Response] = []

    def pause(self) -> bool:
        """Pause the first caller until released; later callers pass."""
        if self.paused.is_set():
            return False
        self.writer = threading.get_ident()
        self.paused.set()
        assert self.release.wait(HANG_GUARD_SECONDS)
        return True

    def note_lock(self) -> None:
        # Another thread asks for the writer's lock while it is paused: the erase.
        if self.paused.is_set() and threading.get_ident() != self.writer:
            self.settled.set()

    def erase(self, client: httpx.Client, headers: dict[str, str]) -> threading.Thread:
        def run() -> None:
            try:
                self.erased.append(
                    client.post("/v1/privacy/erase", headers=headers, json={"confirm": "erase"})
                )
            finally:
                self.settled.set()

        thread = threading.Thread(target=run)
        thread.start()
        return thread


def erase_app(
    data: Path, provider: Provider | None = None
) -> tuple[httpx.Client, Settings, dict[str, str]]:
    settings = Settings(data_dir=data, log_dir=data.parent / "logs")
    application = create_app(settings, provider)
    # Today's automatic ideas attempt is spent, so no startup tick races the test.
    _ = IdeaStore(data / "ideas.json").reserve(datetime.now().astimezone().date(), False)
    token = ensure_local_token(DeviceTokenStore(settings.database_path), data)
    headers = {"X-Max-API": "3", "Authorization": f"Bearer {token.read_text().strip()}"}
    return cast(httpx.Client, TestClient(application)), settings, headers


def race_writer(
    race: Race, writer: threading.Thread, erase: Callable[[], threading.Thread]
) -> None:
    """Writer paused, erase started and settled, writer released, both joined."""
    erasing: threading.Thread | None = None
    try:
        writer.start()
        assert race.paused.wait(HANG_GUARD_SECONDS)
        erasing = erase()
        assert race.settled.wait(HANG_GUARD_SECONDS)
    finally:
        race.release.set()
        writer.join(HANG_GUARD_SECONDS)
        if erasing is not None:
            erasing.join(HANG_GUARD_SECONDS)
    assert not writer.is_alive() and erasing is not None and not erasing.is_alive()
