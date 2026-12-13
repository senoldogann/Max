"""Unit tests: the probe pairings' expectations.

The live pairings run in the apps workflow's probe job on a Mac;
here the pure checks are pinned, above all that a verdict or a 426
naming the wrong side to update fails in both directions.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType


def _load(name: str) -> ModuleType:
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    spec = importlib.util.spec_from_file_location(name, scripts / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


probe_pairs = _load("run_probe_pairs")

type _Json = bool | int | float | str | list[_Json] | dict[str, _Json] | None


def _ok_verdict() -> dict[str, _Json]:
    return {
        "verdict": "ok",
        "app_api": 3,
        "engine_api": 3,
        "steps": probe_pairs.EXPECTED_STEPS,
        "reply": "Probe reply.",
        "approval": "allowed",
        "policy_categories": 7,
    }


def test_the_expected_side_follows_the_versions() -> None:
    assert probe_pairs.expected_side(3, 3) is None
    assert probe_pairs.expected_side(3, 4) == "app"
    assert probe_pairs.expected_side(4, 3) == "mac"


def test_a_same_version_session_passes_and_a_short_one_fails() -> None:
    assert probe_pairs.check_verdict(_ok_verdict(), 3, 3) == []
    short = _ok_verdict()
    short["steps"] = ["version", "list"]
    assert probe_pairs.check_verdict(short, 3, 3)
    refused = _ok_verdict()
    refused["verdict"] = "update-needed"
    assert probe_pairs.check_verdict(refused, 3, 3)


def test_an_update_needed_verdict_must_name_the_right_side() -> None:
    app_side: dict[str, _Json] = {
        "verdict": "update-needed",
        "side": "app",
        "app_api": 3,
        "engine_api": 4,
        "message": "Update this app: maxd no longer speaks API version 3.",
    }
    assert probe_pairs.check_verdict(app_side, 3, 4) == []
    mac_side: dict[str, _Json] = {
        "verdict": "update-needed",
        "side": "mac",
        "app_api": 4,
        "engine_api": 3,
        "message": "Update Max on the Mac: maxd no longer speaks API version 4.",
    }
    assert probe_pairs.check_verdict(mac_side, 4, 3) == []


def test_a_planted_wrong_side_in_the_app_message_fails() -> None:
    wrong_word: dict[str, _Json] = {
        "verdict": "update-needed",
        "side": "app",
        "app_api": 3,
        "engine_api": 4,
        "message": "Update Max on the Mac: maxd no longer speaks API version 3.",
    }
    assert probe_pairs.check_verdict(wrong_word, 3, 4)
    wrong_field = dict(wrong_word, side="mac", message="Update this app.")
    assert probe_pairs.check_verdict(wrong_field, 3, 4)
    swapped: dict[str, _Json] = {
        "verdict": "update-needed",
        "side": "app",
        "app_api": 4,
        "engine_api": 3,
        "message": "Update this app: maxd no longer speaks API version 4.",
    }
    assert probe_pairs.check_verdict(swapped, 4, 3)


def test_a_session_that_ran_despite_a_mismatch_fails() -> None:
    verdict = _ok_verdict()
    verdict["engine_api"] = 4
    assert probe_pairs.check_verdict(verdict, 3, 4)


def test_the_raw_426_must_carry_the_code_version_and_side() -> None:
    app_side: dict[str, _Json] = {
        "detail": {
            "code": "api_version_mismatch",
            "error": "This app is too old for your Mac. Update Max and try again.",
            "api_version": 4,
        }
    }
    assert probe_pairs.check_raw(426, app_side, 3, 4) == []
    mac_side: dict[str, _Json] = {
        "detail": {
            "code": "api_version_mismatch",
            "error": "Max on your Mac is older than this app. Update Max on the Mac and try again.",
            "api_version": 3,
        }
    }
    assert probe_pairs.check_raw(426, mac_side, 4, 3) == []


def test_a_planted_wrong_side_in_the_engine_sentence_fails() -> None:
    wrong: dict[str, _Json] = {
        "detail": {
            "code": "api_version_mismatch",
            "error": "Max on your Mac is older than this app. Update Max on the Mac and try again.",
            "api_version": 4,
        }
    }
    assert probe_pairs.check_raw(426, wrong, 3, 4)
    wrong_other: dict[str, _Json] = {
        "detail": {
            "code": "api_version_mismatch",
            "error": "This app is too old for your Mac. Update Max and try again.",
            "api_version": 3,
        }
    }
    assert probe_pairs.check_raw(426, wrong_other, 4, 3)


def test_the_raw_answer_must_match_the_pairing() -> None:
    assert probe_pairs.check_raw(200, [], 3, 3) == []
    assert probe_pairs.check_raw(426, {}, 3, 3)
    assert probe_pairs.check_raw(200, [], 3, 4)
    no_code: dict[str, _Json] = {"detail": {"error": "This app is too old.", "api_version": 4}}
    assert probe_pairs.check_raw(426, no_code, 3, 4)
    wrong_version: dict[str, _Json] = {
        "detail": {
            "code": "api_version_mismatch",
            "error": "This app is too old.",
            "api_version": 3,
        }
    }
    assert probe_pairs.check_raw(426, wrong_version, 3, 4)


def test_the_provider_script_covers_two_sessions() -> None:
    turns = probe_pairs.provider_script()["turns"]
    kinds = [step["type"] for turn in turns for step in turn]
    assert kinds == ["text", "approval", "text", "approval"]
    labels = [step["label"] for turn in turns for step in turn if step["type"] == "approval"]
    # The approval label must classify as a send, or the gate never asks.
    assert labels == ["Send reply", "Send reply"]
