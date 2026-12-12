"""Unit tests: the upgrade seed plan (task 364).

The seed script runs against the old build through the public API, so
its provider script and manifest hashing are plain data here; the live
seed/verify cycle runs in apps/scripts/upgrade-smoke.sh on a Mac.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType


def _load(name: str) -> ModuleType:
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location(name, scripts / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


upgrade_data = _load("upgrade_data")
upgrade_manifest = _load("upgrade_manifest")


def test_the_old_script_covers_every_seeded_run() -> None:
    turns = upgrade_data.provider_script("old")["turns"]
    # Long and short conversations, two approvals, a failure, a stop.
    assert len(turns) == upgrade_data.LONG_TURNS + upgrade_data.SHORT_TURNS + 4
    kinds = [step["type"] for turn in turns for step in turn]
    assert kinds.count("approval") == 2
    assert kinds.count("error") == 1
    assert kinds.count("wait") == 1
    # The approval label must classify as a send, or the gate never asks.
    labels = [step["label"] for turn in turns for step in turn if step["type"] == "approval"]
    assert labels == ["Send reply", "Send reply"]


def test_the_new_script_is_the_one_chat_round() -> None:
    assert upgrade_data.provider_script("new") == {
        "turns": [[{"type": "text", "text": upgrade_data.CHAT_REPLY}]]
    }


def test_transcript_hashing_ignores_ids_and_timestamps() -> None:
    before = [
        {"role": "user", "text": "hi", "run_state": None, "failure": None, "id": "a"},
        {"role": "assistant", "text": "hello", "run_state": "done", "failure": None, "id": "b"},
    ]
    after = [dict(message, id="changed", created_at="later") for message in before]
    assert upgrade_manifest.canonical_hash(upgrade_manifest.transcript(before)) == (
        upgrade_manifest.canonical_hash(upgrade_manifest.transcript(after))
    )
    dropped = before[:1]
    assert upgrade_manifest.canonical_hash(upgrade_manifest.transcript(dropped)) != (
        upgrade_manifest.canonical_hash(upgrade_manifest.transcript(before))
    )
