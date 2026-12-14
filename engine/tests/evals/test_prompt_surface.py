"""The prompt surface snapshot: what Max tells the model is reviewed as a diff (task 337)."""

from pathlib import Path

from maxd.agent.tools.mcp_server import CORE_TOOLS
from maxd.agent.tools.registry import ToolSpec
from support.evals.surface import (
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
    assert sorted(files) == ["prompt-run.txt", "tool-alpha.txt", "tool-zeta.txt"]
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
    # request_secret (task 576) stays deferred: asking for a secret is rare,
    # and the prompt line naming it is what sends the model to ToolSearch.
    served = {spec.name for spec in served_tools()}
    assert served >= CORE_TOOLS
    assert served - CORE_TOOLS == {
        "browser_action_save",
        "browser_action_run",
        "desktop_act",
        "goal_list",
        "goal_create",
        "goal_update_progress",
        "schedule_list",
        "schedule_create",
        "calendar_events",
        "reminders_list",
        "web_fetch",
        # Task 321: the shell tools are deferred like the goal tools;
        # the prompt names shell_run, so ToolSearch loads it on demand.
        "shell_run",
        "shell_poll",
        "shell_kill",
        "vault_list",
        "fill_secret",
        "present_page",
        "request_secret",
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
    }
