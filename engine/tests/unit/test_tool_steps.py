"""Unit tests for the persisted tool step: its closed kinds and targets (task 548).

A step is an account, never content, so the null cases matter as much as
the named ones: every extractor is pinned with the argument that must
not reach a step beside the one that may.
"""

import re
from pathlib import Path
from typing import cast

import pytest

from maxd.tool_step_targets import (
    TOOL_STEP_TOOLS,
    app_target,
    file_target,
    host_target,
    step_counts,
    step_kind,
    step_target,
)
from maxd.tool_steps import (
    TOOL_STEP_KINDS,
    ToolStepCounts,
    ToolStepReason,
    call_outcome,
    clear_step_refusal,
    note_step_refusal,
    take_step_refusal,
)

#: The tools the engine registers today, as in ``test_actions``: a scan
#: that silently finds nothing fails here instead of passing empty.
EXPECTED_TOOLS = {
    "browser_navigate",
    "browser_look",
    "browser_find",
    "browser_act",
    "browser_check",
    "browser_screenshot",
    "browser_upload",
    "browser_extension_load",
    "browser_extension_list",
    "browser_extension_remove",
    "browser_console",
    "browser_network",
    "browser_extract",
    "browser_history",
    "browser_links",
    "browser_viewport",
    "browser_tabs",
    "browser_wait_text",
    "browser_action_save",
    "browser_action_run",
    "desktop_look",
    "desktop_search",
    "desktop_act",
    "desktop_apps",
    "goal_list",
    "goal_create",
    "goal_update_progress",
    "schedule_list",
    "schedule_create",
    "schedule_delete",
    "memory_recall",
    "memory_write",
    "memory_append",
    "memory_edit",
    "present_items",
    "present_page",
    "ask_owner",
    "calendar_events",
    "reminders_list",
    "messages_read",
    "messages_send",
    "one_time_code",
    "web_fetch",
    "flight_search",
    "watch_video",
    "generate_image",
    "request_secret",
    "shell_run",
    "shell_poll",
    "shell_kill",
    "fill_secret",
    "vault_list",
}

_SPEC = re.compile(r'(?:_spec|ToolSpec)\(\s*"([a-z][a-z_0-9]*)"')


def _registered_tool_names() -> set[str]:
    tools_dir = Path(__file__).parents[2] / "src" / "maxd" / "agent" / "tools"
    names: set[str] = set()
    for path in sorted(tools_dir.glob("*.py")):
        names.update(_SPEC.findall(path.read_text(encoding="utf-8")))
    return names


def test_the_kind_set_is_the_closed_spec_list() -> None:
    assert TOOL_STEP_KINDS == (
        "page_open",
        "page_read",
        "page_act",
        "page_search",
        "web_search",
        "web_fetch",
        "app_open",
        "app_read",
        "app_act",
        "calendar_read",
        "calendar_write",
        "reminder_write",
        "memory_search",
        "memory_write",
        "soul_write",
        "identity_write",
        "goal_read",
        "goal_write",
        "schedule_read",
        "schedule_write",
        "file_read",
        "file_write",
        "file_move",
        "file_trash",
        "command_run",
        "approval_ask",
        "subagent_start",
    )


def test_every_registered_tool_is_classified() -> None:
    assert _registered_tool_names() == EXPECTED_TOOLS
    # The table names every registered tool, plus the CLI's own search and
    # its sub-agent start (task 547), and nothing else: a new tool missing
    # here fails this test.
    assert set(TOOL_STEP_TOOLS) == EXPECTED_TOOLS | {"web_search", "subagent"}
    assert all(kind in TOOL_STEP_KINDS for kind in TOOL_STEP_TOOLS.values() if kind)


@pytest.mark.parametrize(
    ("tool", "kind"),
    [
        ("browser_navigate", "page_open"),
        ("browser_look", "page_read"),
        ("browser_find", "page_search"),
        ("browser_act", "page_act"),
        ("browser_check", "page_act"),
        ("browser_screenshot", "page_read"),
        ("browser_upload", "page_act"),
        ("browser_console", "page_read"),
        ("browser_network", "page_read"),
        ("browser_extract", "page_read"),
        ("browser_extension_list", "page_read"),
        ("browser_extension_load", "page_act"),
        ("browser_extension_remove", "page_act"),
        ("web_fetch", "web_fetch"),
        ("web_search", "web_search"),
        ("flight_search", "web_search"),
        ("desktop_look", "app_read"),
        ("desktop_act", "app_act"),
        ("desktop_apps", "app_read"),
        ("calendar_events", "calendar_read"),
        ("reminders_list", "calendar_read"),
        ("memory_recall", "memory_search"),
        ("memory_append", "memory_write"),
        ("goal_list", "goal_read"),
        ("goal_create", "goal_write"),
        ("goal_update_progress", "goal_write"),
        ("schedule_list", "schedule_read"),
        ("schedule_create", "schedule_write"),
        # Cards and a question are part of the answer, so no step.
        ("present_items", None),
        ("present_page", None),
        ("ask_owner", None),
        ("request_secret", None),
        ("shell_run", "command_run"),
        ("shell_poll", None),
        ("shell_kill", "command_run"),
        ("vault_list", None),
        ("fill_secret", "page_act"),
    ],
)
def test_each_tool_maps_to_its_kind(tool: str, kind: str | None) -> None:
    assert step_kind(tool, {}) == kind


def test_a_soul_write_is_its_own_kind() -> None:
    assert step_kind("memory_write", {"file": "soul"}) == "soul_write"
    assert step_kind("memory_write", {"file": "memory"}) == "memory_write"
    assert step_kind("memory_write", {}) == "memory_write"


def test_a_tool_without_a_kind_raises() -> None:
    with pytest.raises(KeyError):
        step_kind("teleport", {})


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("https://example.com/path?q=secret", "example.com"),
        ("http://sub.example.co.uk/", "sub.example.co.uk"),
        ("https://EXAMPLE.com./", "example.com"),
        # Port and userinfo are stripped, never carried.
        ("https://user:password@example.com:8443/x", "example.com"),
        ("https://münchen.de/", "xn--mnchen-3ya.de"),
        ("https://xn--mnchen-3ya.de/", "xn--mnchen-3ya.de"),
        # A lookalike stays punycode (security review of PR 628).
        ("https://xn--pple-43d.com/", "xn--pple-43d.com"),
        ("https://\u0430pple.com/", "xn--pple-43d.com"),
    ],
)
def test_a_url_gives_its_host_only(url: str, host: str) -> None:
    assert host_target(url) == host


@pytest.mark.parametrize(
    "url",
    [
        "file:///Users/owner/secret.txt",
        "data:text/plain;base64,c2VjcmV0",
        "javascript:alert(1)",
        "about:blank",
        "ftp://example.com/file",
        # IP literals and names that only resolve on the owner's
        # network give no target.
        "https://127.0.0.1:8770/",
        "http://192.168.1.10/admin",
        "http://[::1]/",
        "http://[fe80::1]/",
        "https://localhost:3000/",
        "https://nas/",
        "https://printer.local/",
        "https://wiki.internal/",
        # A browser folds these to a loopback or local name; a step may
        # not name one (review-553 finding 1).
        "https://127.0.0.1\u3164/",
        "https://169.254.169.254\uffa0/",
        "https://127.0.0.1\U000e0100/",
        "https://\U0001d7cf\U0001d7ce\U0001d7d9.\U0001d7ce.\U0001d7ce.\U0001d7cf/",
        "https://foo.\U0001f13b\U0001f13e\U0001f132\U0001f130\U0001f13b/",
        # Malformed and non-string values give nothing.
        "not a url",
        "https://exa mple.com/",
        "https://example.com\\@evil.example/",
        "",
        None,
        42,
        ["https://example.com/"],
    ],
)
def test_a_url_that_must_not_be_named_gives_none(url: object) -> None:
    assert host_target(url) is None


@pytest.mark.parametrize(
    ("value", "name"),
    [
        ("/Users/owner/Documents/report.pdf", "report.pdf"),
        ("report.pdf", "report.pdf"),
        ("/Users/owner/Downloads/.hidden", ".hidden"),
        ("C:\\Users\\owner\\report.pdf", "report.pdf"),
    ],
)
def test_a_file_gives_its_name_without_the_folder(value: str, name: str) -> None:
    assert file_target(value) == name


@pytest.mark.parametrize("value", ["", "/", ".", "..", "/Users/owner/", None, 7])
def test_a_file_value_that_names_nothing_gives_none(value: object) -> None:
    # A trailing folder names no file the step may claim.
    assert file_target(value) is None


def test_a_folder_path_gives_its_last_name_only_as_a_file_name() -> None:
    # The extractor cannot tell a folder from a file; the upload tool
    # refuses folders before the gate, so a step only ever sees files.
    assert file_target("/Users/owner/Documents") == "Documents"


@pytest.mark.parametrize(
    ("value", "name"),
    [("Safari", "Safari"), ("com.apple.Safari", "com.apple.Safari"), ("  Notes  ", "Notes")],
)
def test_an_app_gives_its_name(value: str, name: str) -> None:
    assert app_target(value) == name


@pytest.mark.parametrize(
    "value", ["", "   ", "/Applications/Safari.app", "a/b", None, 3, "x" * 201]
)
def test_an_app_value_that_is_not_a_name_gives_none(value: object) -> None:
    assert app_target(value) is None


@pytest.mark.parametrize(
    ("tool", "arguments", "target"),
    [
        ("browser_navigate", {"url": "https://example.com/x"}, "example.com"),
        ("web_fetch", {"url": "https://example.com/x", "mode": "text"}, "example.com"),
        ("desktop_look", {"app": "Safari"}, "Safari"),
        ("desktop_look", {}, None),
        ("browser_upload", {"files": ["/Users/owner/report.pdf"]}, "report.pdf"),
        # Several files: the count says how many, no name is singled out.
        ("browser_upload", {"files": ["/a/one.pdf", "/b/two.pdf"]}, None),
        ("browser_upload", {"files": []}, None),
        ("memory_write", {"file": "soul", "content": "secret"}, "SOUL.md"),
        ("memory_write", {"file": "memory", "content": "secret"}, "MEMORY.md"),
        ("memory_write", {"file": "other"}, None),
        ("memory_append", {"text": "a lasting fact"}, "MEMORY.md"),
        # Refs, labels, queries and content never enter a step.
        ("browser_act", {"steps": [{"action": "type", "text": "secret"}]}, None),
        ("desktop_act", {"steps": [{"action": "open", "app": "Safari"}]}, None),
        ("memory_recall", {"query": "what did I say about the bank"}, None),
        ("browser_find", {"text": "account number"}, None),
        ("browser_look", {}, None),
        ("browser_check", {}, None),
        ("browser_screenshot", {"ref": "e12"}, None),
        ("web_search", {"query": "owner's secret search"}, None),
        # The search's route, dates and party are never a step's target;
        # only the fixed Kiwi.com endpoint host is named.
        (
            "flight_search",
            {
                "origin": "IST",
                "destination": "LHR",
                "departure": "2030-05-01",
                "adults": 2,
            },
            "mcp.kiwi.com",
        ),
        ("goal_create", {"title": "Secret goal", "category": "work"}, None),
        ("goal_update_progress", {"goal_id": "g1", "note": "secret"}, None),
        ("schedule_create", {"prompt": "secret prompt"}, None),
        ("calendar_events", {"from": "2026-12-14", "to": "2026-12-15"}, None),
        ("reminders_list", {}, None),
        ("present_items", {"items": [{"title": "Secret card"}]}, None),
        ("ask_owner", {"question": "Secret question?"}, None),
        # The extension folder and id, and the secret card's copy, are
        # never a step's target.
        ("browser_extension_load", {"path": "/Users/owner/extensions/secret"}, None),
        ("browser_extension_remove", {"extension_id": "abcdefgh"}, None),
        ("request_secret", {"label": "Password", "site": "example.com"}, None),
        # A shell command, its folder and a job id are never a step's
        # target (review-424-r3).
        ("shell_run", {"command": "rm secret.txt", "cwd": "/Users/owner"}, None),
        ("shell_poll", {"job_id": "job-1"}, None),
        ("shell_kill", {"job_id": "job-1"}, None),
    ],
)
def test_the_target_allowlist(tool: str, arguments: dict[str, object], target: str | None) -> None:
    assert step_target(tool, arguments) == target


def test_counts_come_from_the_arguments_only() -> None:
    assert step_counts("browser_upload", {"files": ["a", "b"]}) == ToolStepCounts(files=2)
    assert step_counts(
        "browser_act", {"steps": [cast("dict[str, object]", {})] * 3}
    ) == ToolStepCounts(items=3)
    assert step_counts("desktop_act", {"steps": [cast("dict[str, object]", {})]}) == ToolStepCounts(
        items=1
    )
    assert step_counts("browser_upload", {"files": "a"}) == ToolStepCounts()
    assert step_counts("goal_list", {}) == ToolStepCounts()
    assert ToolStepCounts(files=2).to_dict() == {"files": 2}
    assert ToolStepCounts().to_dict() == {}


@pytest.mark.parametrize(
    ("is_error", "refusal", "outcome", "reason"),
    [
        (False, None, "ok", None),
        # A refusal noted for a call that still succeeded is not its story.
        (False, "owner_denied", "ok", None),
        (True, None, "failed", "tool_error"),
        (True, "owner_denied", "denied", "owner_denied"),
        (True, "policy_blocked", "denied", "policy_blocked"),
        (True, "policy_unreadable", "denied", "policy_unreadable"),
        (True, "hard_denied", "denied", "hard_denied"),
        (True, "owner_control", "denied", "owner_control"),
        (True, "approval_expired", "timed_out", "approval_expired"),
        (True, "already_asking", "denied", "already_asking"),
        (True, "run_ended", "stopped", "run_ended"),
        (True, "cancelled", "stopped", "cancelled"),
    ],
)
def test_call_outcomes(
    is_error: bool, refusal: str | None, outcome: str, reason: str | None
) -> None:
    assert call_outcome(is_error, cast("ToolStepReason | None", refusal)) == (outcome, reason)


def test_the_refusal_note_is_taken_once() -> None:
    clear_step_refusal()
    assert take_step_refusal() is None
    note_step_refusal("policy_blocked")
    assert take_step_refusal() == "policy_blocked"
    assert take_step_refusal() is None
