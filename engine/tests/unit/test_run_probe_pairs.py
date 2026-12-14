"""Unit tests: the probe pairings' expectations.

The live pairings run in the apps workflow's probe job on a Mac;
here the pure checks are pinned, above all that a verdict or a 426
naming the wrong side to update fails in both directions.
"""

import importlib.util
import socket
import sys
from pathlib import Path
from types import ModuleType


def _load(name: str) -> ModuleType:
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location(name, scripts / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


probe_scratch = _load("probe_scratch")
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


def test_an_error_verdict_reports_its_step_and_error() -> None:
    # Found on CI (PR #380): all four pairings printed only
    # "verdict is 'error'", hiding the step that failed.
    verdict: dict[str, _Json] = {
        "verdict": "error",
        "app_api": 3,
        "engine_api": 3,
        "step": "approval",
        "error": "the approval was not allowed",
    }
    errors = probe_pairs.check_verdict(verdict, 3, 3)
    assert errors and "approval" in errors[0] and "not allowed" in errors[0]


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
    assert kinds == ["text", "text", "approval", "text", "approval"]
    labels = [step["label"] for turn in turns for step in turn if step["type"] == "approval"]
    # The approval label must classify as a send, or the gate never asks.
    assert labels == ["Send reply", "Send reply"]


HOME = Path("/Users/someone")


def test_the_owner_engine_ports_and_data_are_refused(tmp_path: Path) -> None:
    ok = probe_scratch.scratch_violations(tmp_path, 18780, 18781, HOME)
    assert ok == []
    assert probe_scratch.scratch_violations(tmp_path, 8770, 18781, HOME)
    assert probe_scratch.scratch_violations(tmp_path, 8769, 8770, HOME)
    assert probe_scratch.scratch_violations(tmp_path, 8771, 8772, HOME)
    owner_data = tmp_path / "Library" / "Application Support" / "Max"
    inside = owner_data / "probe"
    inside.mkdir(parents=True)
    assert probe_scratch.scratch_violations(inside, 18780, 18781, tmp_path)
    assert probe_scratch.scratch_violations(owner_data, 18780, 18781, tmp_path)
    assert probe_scratch.scratch_violations(tmp_path, 18780, 18781, tmp_path)


def test_a_symlink_into_the_owner_data_is_refused(tmp_path: Path) -> None:
    owner_data = tmp_path / "Library" / "Application Support" / "Max"
    owner_data.mkdir(parents=True)
    link = tmp_path / "work"
    link.symlink_to(owner_data)
    assert probe_scratch.scratch_violations(link, 18780, 18781, tmp_path)


def test_the_engine_environment_keeps_only_scratch_max_values(tmp_path: Path) -> None:
    inherited = {
        "PATH": "/usr/bin",
        "MAX_DATA_DIR": "/Users/someone/Library/Application Support/Max",
        "MAX_PORT": "8770",
        "MAX_PROVIDER": "claude-subscription",
        "MAX_OPENCODE_GO_KEY": "secret",
    }
    env = probe_scratch.engine_env(inherited, tmp_path, 18780, 18781, tmp_path / "s.json")
    assert env["PATH"] == "/usr/bin"
    assert env["MAX_DATA_DIR"] == str(tmp_path / "data")
    assert env["MAX_PORT"] == "18780"
    assert env["MAX_TAILNET_PORT"] == "18781"
    assert env["MAX_PROVIDER"] == "scripted"
    assert "MAX_OPENCODE_GO_KEY" not in env


def test_a_served_port_is_reported_and_a_free_one_is_not() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        busy: int = server.getsockname()[1]
        assert probe_scratch.listening_ports([busy]) == [busy]
    assert probe_scratch.listening_ports([busy]) == []
