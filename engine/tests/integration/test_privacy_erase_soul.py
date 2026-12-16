"""SOUL.md writes in flight when the owner erases Max (recheck-386-r2, fix 2).

Found in recheck-386-r2: SOUL.md writes were guarded only by their
compare-and-swap. When the owner never edited SOUL.md, it equals the
template the erase reseeds, so a stopped run's approved ``memory_write``
or an owner save queued behind the erase matched the fresh file and landed
text written from the erased data. Each test pauses the writer after it read
and before it takes the lock, erases through the real route, then releases.
"""

import asyncio
import threading
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import ToolResult
from maxd.erase_generation import ERASE_GENERATION
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.files import MemoryChangedError
from maxd.memory.writer import MemoryWriter
from support.erase_race import Race, erase_app, race_writer
from support.gates import FullAutoGate

ERASED_LINE = "Answer like zqmOLDSOULzq, who the owner talked about."


def _template_soul() -> str:
    return (DEFAULT_TEMPLATES_DIR / "SOUL.md").read_text(encoding="utf-8")


#: One added line, small enough for the approval card.
ERASED_SOUL = f"{_template_soul().rstrip()}\n\n{ERASED_LINE}\n"


def _paused_before(monkeypatch: pytest.MonkeyPatch, name: str, race: Race) -> Callable[..., Any]:
    original: Callable[..., Any] = getattr(MemoryWriter, name)

    def preempted(self: MemoryWriter, *args: Any, **kwargs: Any) -> Any:
        _ = race.pause()
        return original(self, *args, **kwargs)

    monkeypatch.setattr(MemoryWriter, name, preempted)
    return original


def test_a_run_soul_write_read_before_the_erase_is_refused_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """recheck-386-r2 fix 2: a stopped run's approved memory_write, queued
    behind the erase, matched the reseeded template and wrote its SOUL.md."""
    client, settings, local = erase_app(tmp_path / "data")
    race = Race()
    _ = _paused_before(monkeypatch, "standing_write", race)
    with client:
        files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
        assert files.read().soul == _template_soul()
        tools = MemoryTools(
            files, FullAutoGate(), settings.data_dir / "memory-backups", settings.database_path
        ).registry()
        revision = files.read().soul_revision
        results: list[ToolResult] = []

        def write() -> None:
            results.append(
                asyncio.run(
                    tools.call(
                        RunContext(
                            "stopped-run",
                            "full_auto",
                            None,
                            "erased-chat",
                            ConversationTaint(False),
                        ),
                        "memory_write",
                        {"file": "soul", "revision": revision, "content": ERASED_SOUL},
                    )
                )
            )

        race_writer(race, threading.Thread(target=write), lambda: race.erase(client, local))
    assert [response.status_code for response in race.erased] == [200]
    assert (settings.data_dir / "SOUL.md").read_text(encoding="utf-8") == _template_soul()
    assert results[0].is_error
    assert "changed since you read it" in results[0].text


def test_an_owner_soul_save_queued_behind_the_erase_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """recheck-386-r2 fix 2: a device's SOUL.md save sent just before the
    erase reached the lock after it and landed on the reseeded template."""
    client, settings, local = erase_app(tmp_path / "data")
    race = Race()
    _ = _paused_before(monkeypatch, "owner_save", race)
    with client:
        base = client.get("/v1/memory/soul", headers=local).json()["sha256"]
        body = {"content": ERASED_SOUL, "base_sha256": base}
        saved: list[int] = []

        def save() -> None:
            saved.append(client.put("/v1/memory/soul", headers=local, json=body).status_code)

        race_writer(race, threading.Thread(target=save), lambda: race.erase(client, local))
    assert [response.status_code for response in race.erased] == [200]
    assert saved == [409]
    assert (settings.data_dir / "SOUL.md").read_text(encoding="utf-8") == _template_soul()


def test_a_compare_and_swap_read_before_an_erase_is_refused(tmp_path: Path) -> None:
    """recheck-386-r2 fix 2: ``replace_if_current`` had no erase check, so a
    base read before the erase matched the reseeded template."""
    files = MemoryFiles(tmp_path / "data", DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    base = sha256(_template_soul().encode("utf-8")).hexdigest()
    read_at = ERASE_GENERATION.current()
    _ = ERASE_GENERATION.advance()
    with pytest.raises(MemoryChangedError):
        _ = files.write_if_current("soul", ERASED_SOUL, base, read_at)
    assert files.read().soul == _template_soul()
    # Read after the erase, the same write goes through.
    _ = files.write_if_current("soul", ERASED_SOUL, base, ERASE_GENERATION.current())
    assert ERASED_LINE in files.read().soul
