"""Task 875: the GitHub app/engine decode job stalled on a located message."""

import asyncio
import socket
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI

from maxd import main
from maxd.api import permissions, routes
from maxd.desktop.permissions import permission_report
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
from maxd.store.local_token import ensure_local_token
from support.steering_server import serve
from support.waits import HANG_GUARD_SECONDS

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
from decode_fixture_engine import capture_provider_script
from decode_fixture_routes import Capture, capture_scripted
from upgrade_client import connect
from upgrade_data import seed_conversations
from upgrade_ideas import seed_ideas
from upgrade_json import as_list, as_object, objects, text


def _capture(settings: Settings, capture: Capture) -> None:
    devices = DeviceTokenStore(settings.database_path)
    devices.create_device_token("Fixture phone")
    token = ensure_local_token(devices, settings.data_dir).read_text().strip()
    client = connect(f"http://127.0.0.1:{settings.port}", token, 3)
    stopped = seed_conversations(client)[-1]
    store = RunStore(settings.database_path)
    (seed_run,) = store.list_runs(stopped)
    assert store.event_types(seed_run.id) == ["text_delta", "error"]
    seed_ideas(client)
    capture_scripted(client, capture, settings.data_dir)
    (active,) = objects(capture.bodies["runs-active"])
    assert store.event_types(text(active, "id")) == ["text_delta", "error"]


@pytest.mark.parametrize("legacy", [False, True])
def test_optional_sends_leave_the_approval_for_its_own_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, legacy: bool
) -> None:
    """In apps.yml a location took the approval turn; the reverse pairing
    also stopped a running job before the provider consumed its turn."""
    absent: set[str] = {"turn_location", "feed_generate", "provider_models"} if legacy else set()
    features = tuple(name for name in routes.VERSION_FEATURES if name not in absent)
    monkeypatch.setattr(routes, "VERSION_FEATURES", features)
    monkeypatch.setattr(
        permissions, "read_permissions", lambda: permission_report(False, False, "denied", "denied")
    )
    omitted: frozenset[str] = (
        frozenset({"turn-location", "feed-prompt", "provider-models"}) if legacy else frozenset()
    )
    capture = Capture(tmp_path, omitted_gets=omitted)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        script = capture_provider_script(tmp_path)
        settings = Settings(
            data_dir=tmp_path / "engine",
            test_mode=True,
            port=int(listener.getsockname()[1]),
            provider="scripted",
            scripted_provider_file=script,
        )

        async def local_server(config: Settings, app: FastAPI) -> None:
            async with serve(listener, app), asyncio.timeout(HANG_GUARD_SECONDS):
                await asyncio.to_thread(_capture, config, capture)

        monkeypatch.setattr(main, "_serve", local_server)
        run_scripted = main._run_scripted  # pyright: ignore[reportPrivateUsage]
        asyncio.run(run_scripted(settings, main.ScriptedConfig(script)))

    sources = {str(entry["name"]): entry["source"] for entry in capture.entries}
    assert sources["approval-decision"] == "live"
    assert as_object(capture.bodies["approval-decision"])["status"] == "allowed"
    assert sources["run-stop"] == "live"
    assert sources["message-edit"] == "live"
    for name in ("message-send-located", "feed-prompt-save", "feed-generate"):
        assert sources[name] == ("synthesised" if legacy else "live")
    if legacy:
        assert not omitted.intersection(capture.bodies)
    else:
        assert sources["feed-prompt"] == sources["provider-models"] == "live"
        assert as_list(capture.bodies["provider-models"])
