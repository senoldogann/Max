"""The owner erase against what recheck-386-r2 found on PR #386 (task 457).

The first test is the recheck's probe (/w/rr-386-probes/test_probe_window.py)
turned into a regression test. Every test builds ``Settings(data_dir=…)``
under ``tmp_path``; nothing here can touch the owner's install.
"""

import os
import threading
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maxd.api import create_app, idea_generation
from maxd.api.not_started import ERASE_IN_PROGRESS
from maxd.browser.service import BrowserService
from maxd.memory import DEFAULT_TEMPLATES_DIR
from maxd.privacy import erase as erase_module
from maxd.providers.base import Done, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.local_token import ensure_local_token
from support.run_resume import TurnProvider, wait_for
from support.schedule_proof import pair_device
from support.waits import HANG_GUARD_SECONDS

MARK = "zqmOLDFACTzq"
_ERASE = {"confirm": "erase"}


def _never_due(local: datetime, last_attempt: date | None, open_count: int) -> bool:
    del local, last_attempt, open_count
    return False


@pytest.fixture(autouse=True)
def _no_daily_ideas(monkeypatch: pytest.MonkeyPatch) -> None:
    """The daily ideas run starts at 09:00 in the owner's zone and calls the provider with the
    test's non-template MEMORY.md. Found by the merge queue on 2026-12-15: from 09:00 UTC every
    run of this file on the runner failed on ``provider.calls == []``. These tests are about the
    erase gate, so the daily run stays off here; its own tests cover it."""
    monkeypatch.setattr(idea_generation, "daily_due", _never_due)


def _setup(tmp_path: Path) -> tuple[FastAPI, Settings, TurnProvider, dict[str, str]]:
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    provider = TurnProvider([[TextDelta("ok"), Done()]])
    app = create_app(settings, provider)
    template = (DEFAULT_TEMPLATES_DIR / "MEMORY.md").read_text(encoding="utf-8")
    (settings.data_dir / "MEMORY.md").write_text(template + f"\n- Lives in {MARK}.\n")
    file = ensure_local_token(DeviceTokenStore(settings.database_path), settings.data_dir)
    token = file.read_text(encoding="utf-8").strip()
    return app, settings, provider, {"X-Max-API": "3", "Authorization": f"Bearer {token}"}


def _hold_files(monkeypatch: pytest.MonkeyPatch) -> tuple[threading.Event, threading.Event]:
    """Hold the erase between its commit and its file removal."""
    inside, release = threading.Event(), threading.Event()
    original = erase_module._erase_and_reseed  # pyright: ignore[reportPrivateUsage]

    def held(data_dir: Path, files: object) -> tuple[int, tuple[str, ...]]:
        inside.set()
        assert release.wait(HANG_GUARD_SECONDS)
        return original(data_dir, files)  # pyright: ignore[reportArgumentType]

    monkeypatch.setattr(erase_module, "_erase_and_reseed", held)
    return inside, release


def _while_erasing(
    client: httpx.Client,
    inside: threading.Event,
    release: threading.Event,
    during: Callable[[], None],
) -> httpx.Response:
    out: list[httpx.Response] = []
    eraser = threading.Thread(
        target=lambda: out.append(client.post("/v1/privacy/erase", json=_ERASE))
    )
    eraser.start()
    try:
        assert inside.wait(HANG_GUARD_SECONDS)
        during()
    finally:
        release.set()
        eraser.join(HANG_GUARD_SECONDS)
    return out[0]


def test_a_message_sent_during_the_erase_is_refused_and_nothing_survives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """recheck-386-r2 fix 1 (probe): a chat created and a message posted while
    the erase thread was between its commit and its file removal answered
    201, the provider was sent the erased MEMORY.md, and the new chat
    survived an erase that answered clean."""
    app, settings, provider, headers = _setup(tmp_path)
    inside, release = _hold_files(monkeypatch)
    answers: list[httpx.Response] = []
    gate_up: list[bool] = []
    with cast(httpx.Client, TestClient(app, headers=headers)) as client:
        before = client.post("/v1/conversations", json={}).json()["id"]

        def send() -> None:
            created = client.post("/v1/conversations", json={})
            chat_id = created.json()["id"] if created.status_code == 201 else before
            sent = client.post(f"/v1/conversations/{chat_id}/messages", json={"text": "hi"})
            answers.extend((created, sent))
            # The browser shares the launcher's gate, so no action relaunches Chrome.
            gate_up.append(cast(BrowserService, app.state.browser).erase_gate.up)

        erased = _while_erasing(client, inside, release, send)
        chats = client.get("/v1/conversations").json()
    for answer in answers:
        assert answer.status_code == 503, answer.text
        assert answer.json()["detail"]["code"] == ERASE_IN_PROGRESS
    assert gate_up == [True]
    assert not any(MARK in prompt for _, prompt in provider.calls)
    assert provider.calls == []
    assert erased.status_code == 200, erased.text
    assert erased.json()["failed_paths"] == []
    assert chats == []
    assert MARK not in (settings.data_dir / "MEMORY.md").read_text(encoding="utf-8")


def test_the_gate_lowers_after_the_erase(tmp_path: Path) -> None:
    """recheck-386-r2 fix 1: the gate must not outlive the erase, or Max
    would refuse every message afterwards."""
    app, _settings, provider, headers = _setup(tmp_path)
    with cast(httpx.Client, TestClient(app, headers=headers)) as client:
        assert client.post("/v1/privacy/erase", json=_ERASE).status_code == 200
        chat_id = client.post("/v1/conversations", json={}).json()["id"]
        posted = client.post(f"/v1/conversations/{chat_id}/messages", json={"text": "hi"})
    assert posted.status_code == 201, posted.text
    assert not cast(BrowserService, app.state.browser).erase_gate.up
    _ = provider


def test_a_revoked_phone_is_closed_as_soon_as_the_rows_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """recheck-386-r2 F1: a just-revoked phone kept Watch, Control and Input
    until the erase's VACUUM and file removal had finished."""
    app, _settings, _provider, headers = _setup(tmp_path)
    inside, release = _hold_files(monkeypatch)
    closed_while_held: list[bool] = []
    with cast(httpx.Client, TestClient(app)) as client:
        device_id, _phone = pair_device(client, headers, "phone", None)
        with app.state.device_sessions.watch(device_id) as closed:
            client.headers.update(headers)

            def check() -> None:
                # The asyncio event is set from the loop; poll it from here.
                wait_for(closed.is_set, "the revoked phone's session to close")
                closed_while_held.append(True)

            erased = _while_erasing(client, inside, release, check)
    assert erased.status_code == 200, erased.text
    assert closed_while_held == [True]


def test_a_chrome_that_did_not_close_names_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """recheck-386-r2 F2: a Chrome close that timed out was only logged, and
    the erase answered clean while Chrome could write the profile back."""

    async def timed_out(self: BrowserService) -> bool:
        return False

    monkeypatch.setattr(BrowserService, "reset", timed_out)
    app, _settings, _provider, headers = _setup(tmp_path)
    with cast(httpx.Client, TestClient(app, headers=headers)) as client:
        erased = client.post("/v1/privacy/erase", json=_ERASE)
    assert erased.status_code == 200, erased.text
    assert erased.json()["failed_paths"] == ["chrome-profile"]


def test_a_sign_in_window_on_the_profile_names_the_profile(tmp_path: Path) -> None:
    """Found in the PR #418 security review (task 555 merged with main's
    erase): the sign-in window is a detached Chrome outside the browser
    service, so the erase's close never reached it; the erase answered clean
    while that Chrome, signed in as the owner, could write the profile back.
    """
    app, settings, _provider, headers = _setup(tmp_path)
    profile = settings.chrome_profile_dir
    (profile / "Default").mkdir(parents=True)
    # A live pid holds the profile, as the sign-in window's Chrome does.
    (profile / "SingletonLock").symlink_to(f"testhost-{os.getpid()}")
    with cast(httpx.Client, TestClient(app, headers=headers)) as client:
        erased = client.post("/v1/privacy/erase", json=_ERASE)
    assert erased.status_code == 200, erased.text
    assert erased.json()["failed_paths"] == ["chrome-profile"]
