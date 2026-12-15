"""Task 675: the reverse-pair job fabricated seven reply targets on stable-20261215."""

import copy
import sys
from pathlib import Path

import pytest

from support.api_compat_baseline import baseline

REPO = Path(__file__).parents[3]
sys.path.insert(0, str(REPO / "engine/scripts"))
import decode_fixture_synth as synth  # noqa: E402
from decode_fixture_table import ENUM_SLOTS  # noqa: E402
from upgrade_json import Json, as_object, parse  # noqa: E402


@pytest.mark.parametrize("old_engine", [True, False])
def test_synthetic_reply_slots_follow_the_captured_schema(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    old_engine: bool,
) -> None:
    head = as_object(parse((REPO / "engine/openapi.json").read_text()))
    old, _ = baseline("stable-20261215")
    slots = [slot for slot in ENUM_SLOTS if slot.fixture == "messages"]
    monkeypatch.setattr(synth, "ENUM_SLOTS", slots)
    row: Json = {"id": "message-1", "run_state": "done"}
    bodies: dict[str, Json] = {"messages": [row]}
    original = copy.deepcopy(bodies)

    entries, coverage = synth.enum_fixtures(
        bodies,
        {"messages": "[MessageOut]"},
        old if old_engine else head,
        tmp_path,
        reference_openapi=head if old_engine else None,
    )

    assert bodies == original
    assert coverage["messages [].run_state"]["done"] == "messages"
    reply_entries = [entry for entry in entries if "reply-to" in str(entry["name"])]
    output = capsys.readouterr().out
    if old_engine:
        assert reply_entries == []
        assert not any("reply_to" in field for field in coverage)
        assert "messages [].reply_to.author" in output
        assert "messages [].reply_to.item.type" in output
    else:
        assert not output
        assert len(reply_entries) == 7
        assert set(coverage["messages [].reply_to.author"]) == {"owner", "max", "schedule", "idea"}
        assert set(coverage["messages [].reply_to.item.type"]) == {"card", "question", "page"}
        for entry in reply_entries:
            fixture = parse((tmp_path / str(entry["file"])).read_text())
            assert isinstance(fixture, list) and fixture
            reply = as_object(as_object(fixture[0])["reply_to"])
            assert isinstance(reply["message_id"], str)
            if "item" in reply:
                assert isinstance(as_object(reply["item"])["id"], str)
