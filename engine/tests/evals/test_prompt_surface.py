"""The prompt surface snapshot: what Max tells the model is reviewed as a diff (task 337)."""

from pathlib import Path

from maxd.agent.tools.registry import ToolSpec
from support.evals.surface import (
    REGENERATE_COMMAND,
    SURFACE_CEILING_CHARS,
    SURFACE_FILE,
    PromptPart,
    current_surface,
    render_surface,
    surface_problem,
)

_ENGINE = Path(__file__).resolve().parents[2]


def test_the_committed_surface_matches_the_code_and_fits_the_ceiling() -> None:
    path = _ENGINE / SURFACE_FILE
    committed = path.read_text(encoding="utf-8") if path.exists() else None
    problem = surface_problem(current_surface(), committed)
    assert problem is None, problem


def test_a_changed_rendering_names_the_regenerate_command() -> None:
    problem = surface_problem("new text\n", "old text\n")
    assert problem is not None
    assert REGENERATE_COMMAND in problem


def test_a_rendering_over_the_ceiling_fails_even_when_committed() -> None:
    big = "x" * (SURFACE_CEILING_CHARS + 1)
    problem = surface_problem(big, big)
    assert problem is not None
    assert str(SURFACE_CEILING_CHARS) in problem


def test_tools_render_sorted_by_name_whatever_the_registry_order() -> None:
    specs = (
        ToolSpec("zeta", "Last.", {"type": "object"}),
        ToolSpec("alpha", "First.", {"type": "object"}),
    )
    rendered = render_surface((PromptPart("run", "Prompt."),), specs)
    assert rendered.index('"alpha"') < rendered.index('"zeta"')
    assert "tools: 2," in rendered
    assert render_surface((PromptPart("run", "Prompt."),), tuple(reversed(specs))) == rendered
