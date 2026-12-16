"""The prompt surface snapshot: what Max tells the model is reviewed as a diff (task 337)."""

import re
from pathlib import Path

from maxd.agent.tools.mcp_server import CORE_TOOLS
from maxd.agent.tools.registry import ToolSpec
from maxd.memory import DEFAULT_TEMPLATES_DIR
from support.evals.surface import (
    PROMPT_VERSION_FILE,
    REGENERATE_COMMAND,
    SURFACE_CEILING_CHARS,
    SURFACE_DIR,
    PromptPart,
    prompt_parts,
    served_tools,
    surface_files,
    surface_problems,
    tool_text,
    write_surface,
)

_ENGINE = Path(__file__).resolve().parents[2]


def test_the_committed_surface_matches_the_code_and_fits_the_ceiling() -> None:
    directory = _ENGINE / SURFACE_DIR
    committed = {
        path.name: path.read_text(encoding="utf-8") for path in sorted(directory.glob("*.txt"))
    }
    problems = surface_problems(prompt_parts(), served_tools(), committed)
    assert problems == (), "\n".join(problems)


def test_a_changed_file_names_the_regenerate_command_and_the_counts() -> None:
    parts = (PromptPart("run", "Prompt.", False),)
    problems = surface_problems(parts, (), {"prompt-run.txt": "Old.\n"})
    assert any(REGENERATE_COMMAND in problem for problem in problems)
    assert any("5 committed characters, 8 rendered" in problem for problem in problems)


def test_a_missing_and_an_extra_file_both_fail() -> None:
    parts = (PromptPart("run", "Prompt.", False),)
    problems = surface_problems(parts, (), {"prompt-stale.txt": "Old.\n"})
    assert any("prompt-run.txt is missing" in problem for problem in problems)
    assert any("prompt-stale.txt is not part of the surface" in problem for problem in problems)


def test_a_rendering_over_the_ceiling_fails_even_when_committed() -> None:
    parts = (PromptPart("run", "x" * (SURFACE_CEILING_CHARS + 1), False),)
    problems = surface_problems(parts, (), surface_files(parts, ()))
    assert any(str(SURFACE_CEILING_CHARS) in problem for problem in problems)


def test_one_file_per_prompt_and_per_tool() -> None:
    specs = (
        ToolSpec("zeta", "Last.", {"type": "object"}),
        ToolSpec("alpha", "First.", {"type": "object"}),
    )
    files = surface_files((PromptPart("run", "Prompt.", True),), specs)
    assert sorted(files) == [
        "prompt-run.txt",
        PROMPT_VERSION_FILE,
        "tool-alpha.txt",
        "tool-zeta.txt",
    ]
    assert files["prompt-run.txt"] == "Prompt.\n"


def test_tool_schemas_render_in_declared_property_order() -> None:
    spec = ToolSpec(
        "fixture",
        "Fixture.",
        {"type": "object", "properties": {"zeta": {"type": "string"}, "alpha": {"type": "string"}}},
    )
    rendered = tool_text(spec)
    assert rendered.index('"zeta"') < rendered.index('"alpha"')


def test_writing_the_surface_removes_stale_files(tmp_path: Path) -> None:
    (tmp_path / "prompt-stale.txt").write_text("Old.\n", encoding="utf-8")
    write_surface(tmp_path, {"prompt-run.txt": "Prompt.\n"})
    assert [path.name for path in tmp_path.glob("*.txt")] == ["prompt-run.txt"]


def test_only_the_core_tools_load_upfront_and_the_rest_stay_deferred() -> None:
    # Task 343: the browser and memory tools, present_items and desktop_look
    # carry anthropic/alwaysLoad; every other served tool is deferred behind
    # the CLI's ToolSearch lookup. A new tool lands in the deferred set here
    # on purpose, so this test makes that choice reviewed, not accidental.
    # desktop_act loads upfront since task 628: deferred, it cost every
    # desktop run a ToolSearch turn before its first open step.
    # request_secret (task 576) stays deferred: asking for a secret is rare,
    # and the prompt line naming it is what sends the model to ToolSearch.
    served = {spec.name for spec in served_tools()}
    assert served >= CORE_TOOLS
    assert served - CORE_TOOLS == {
        # Task 324: apple_script stays deferred like shell_run and
        # calendar_events; the prompt rule naming it sends the model
        # to ToolSearch before its first call.
        "apple_script",
        # Task 634: the owner's Safari and a made login are rare. No prompt
        # line names them; the model finds them through ToolSearch by their
        # descriptions, and neither loads upfront beside the browser tools.
        "safari_open",
        "safari_read",
        "safari_act",
        "browser_create_login",
        "browser_action_save",
        "browser_action_run",
        "desktop_apps",
        "desktop_clipboard_read",
        "desktop_clipboard_write",
        "goal_list",
        "goal_create",
        "goal_update_progress",
        "schedule_list",
        "schedule_create",
        # Task 326: deleting a schedule is rare and asks on a card, so it
        # stays deferred like its siblings.
        "schedule_delete",
        "calendar_events",
        "reminders_list",
        # Task 612: Mail is loaded on request, like the calendar.
        "mail_search",
        "mail_read",
        "mail_draft",
        "contacts_lookup",
        # The writing calendar tools of the schedule work: a run creates an
        # event or a reminder through ToolSearch, as it reads them.
        "calendar_create_event",
        "reminders_create",
        "web_fetch",
        # Task 616: the flight search is asked for on demand, so it waits
        # behind the ToolSearch lookup like web_fetch.
        "flight_search",
        # Task 679: imported history is searched on request, like Mail.
        "history_search",
        # Task 619: help is looked up only when the model needs it.
        "find_help",
        # Task 321: the shell tools are deferred like the goal tools;
        # the prompt names shell_run, so ToolSearch loads it on demand.
        "shell_run",
        "shell_poll",
        "shell_kill",
        # Task 331: reading a video and drawing a picture are rare; their
        # prompt lines name them, which sends the model to ToolSearch.
        "watch_video",
        "generate_image",
        "vault_list",
        "fill_secret",
        "present_page",
        "request_secret",
        # Task 249: asking for the owner's hands is rare, and the prompt
        # line naming it sends the model to ToolSearch.
        "request_owner_help",
        # Task 560: an extension is loaded on request, so its three tools wait
        # behind the ToolSearch lookup like the rest of the deferred set.
        "browser_extension_load",
        "browser_extension_list",
        "browser_extension_remove",
        # The three tab readers of task 557 read what a page already wrote; a
        # run finds them through ToolSearch when a look is not enough, as it
        # finds the other readers.
        "browser_console",
        "browser_network",
        "browser_extract",
        # Task 611: Messages is read or sent on request, and the prompt line
        # naming one_time_code sends the model to ToolSearch for it.
        "messages_read",
        "messages_send",
        "message_draft",
        "one_time_code",
        # Task 615: history, links, viewport, tabs and text waits are asked
        # for when a look is not enough, like the readers above.
        "browser_history",
        "browser_links",
        "browser_viewport",
        "browser_tabs",
        "browser_wait_text",
        # Task 322: the file tools are deferred like the shell tools; the
        # model finds them through ToolSearch when a task names a file.
        "file_read",
        "file_list",
        "file_write",
        "file_edit",
        "file_trash",
        "file_undo",
        "office_file",
    }


def test_the_soul_template_claims_only_access_max_has() -> None:
    """Task 216, from the external review: the shipped SOUL.md template claimed
    access Max did not have, so the model could claim abilities it lacks. Every
    tool name it mentions must be served, and its access claims stay qualified
    the way the lead ruled: calendar (task 286), files shared in chat or in
    granted Mac folders, and messages the owner shares."""
    template = (DEFAULT_TEMPLATES_DIR / "SOUL.md").read_text(encoding="utf-8")
    mentioned = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", template))
    served = {spec.name for spec in served_tools()}
    assert mentioned <= served, f"SOUL.md mentions unserved tools: {sorted(mentioned - served)}"
    assert "calendar" in template
    assert "shared files and messages" in template
    assert "granted Mac folders" in template
