"""The prompt surface: what Max tells the model, rendered as one checked-in file.

The file holds the system prompt of a run with tools and of a tool-free run, then
the schema of every tool a claude-subscription run is served, sorted by name. The
owner's facts (date, time zone, locale) are fixed and SOUL.md and MEMORY.md are the
shipped templates, so the same code renders the same text on any machine.
``tests/evals/test_prompt_surface.py`` fails when the rendering differs from the
committed file or grows past :data:`SURFACE_CEILING_CHARS`; regenerate the file
with :data:`REGENERATE_COMMAND` in the same pull request so a review reads every
change to what the model is told as a diff. Ported from Dot's
``dotagent/evals/prompt_surface.py``.
"""

import json
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from maxd.agent.prompt import (
    TOOL_FREE_BASE_PROMPT,
    base_system_prompt,
    build_system_prompt,
    context_block,
)
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import ToolSpec
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopService
from maxd.main import tool_registry
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.settings import Settings
from support.gates import FullAutoGate

#: The checked-in rendering, relative to ``engine/``.
SURFACE_FILE = Path("tests") / "evals" / "prompt_surface.txt"
#: How to write the file again after an intended change.
REGENERATE_COMMAND = "uv run python scripts/generate_prompt_surface.py"
#: The most characters the rendering may hold. Raise it only in a PR that says why:
#: every character is sent on every run.
SURFACE_CEILING_CHARS = 36_000
#: The owner's facts every rendering and every eval case uses.
FIXED_MOMENT = datetime(2026, 12, 12, 6, 30, tzinfo=UTC)
FIXED_ZONE = "Europe/Istanbul"
FIXED_LOCALE = "tr_TR"


@dataclass(frozen=True, slots=True)
class PromptPart:
    """One system prompt of the surface: what kind of run it belongs to, and its text."""

    name: str
    text: str


def fixed_system_prompt(base: str) -> str:
    """The system prompt over ``base`` with the shipped templates and the fixed day."""
    contents = MemoryFiles(DEFAULT_TEMPLATES_DIR, DEFAULT_TEMPLATES_DIR).read()
    context = context_block(FIXED_MOMENT, FIXED_ZONE, FIXED_LOCALE)
    return build_system_prompt(base, contents, context)


def served_tools() -> tuple[ToolSpec, ...]:
    """Every tool the daemon serves a claude-subscription run, built over a scratch
    data dir; nothing is started, so no browser, desktop or database is touched."""
    with tempfile.TemporaryDirectory() as scratch:
        settings = Settings(data_dir=Path(scratch))
        gate = FullAutoGate()
        browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
        memory = MemoryTools(
            MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR), gate, settings.data_dir
        )
        desktop = DesktopService(MacDriver(settings.data_dir))
        return tool_registry(settings, browser, desktop, gate, memory).specs


def prompt_parts() -> tuple[PromptPart, ...]:
    """The system prompts the surface holds: a run with Max's tools, and a tool-free run."""
    with_tools = fixed_system_prompt(base_system_prompt("claude-subscription"))
    return (
        PromptPart("claude-subscription", with_tools),
        PromptPart("tool-free", fixed_system_prompt(TOOL_FREE_BASE_PROMPT)),
    )


def tools_text(specs: Sequence[ToolSpec]) -> str:
    """Every tool's name, description and input schema, by name, as the model is sent them."""
    ordered: list[dict[str, object]] = [
        {"name": spec.name, "description": spec.description, "input_schema": spec.input_schema}
        for spec in sorted(specs, key=lambda spec: spec.name)
    ]
    return json.dumps(ordered, indent=2, ensure_ascii=False, sort_keys=True)


def render_surface(parts: Sequence[PromptPart], specs: Sequence[ToolSpec]) -> str:
    """The surface as one text: a size summary, each system prompt, then the tools."""
    tools = tools_text(specs)
    described = sum(len(spec.description) for spec in specs)
    summary = [f"{part.name} system prompt: {len(part.text)} characters" for part in parts]
    summary.append(f"tools: {len(specs)}, {len(tools)} characters, {described} in descriptions")
    sections = [f"=== system prompt: {part.name} ===\n{part.text.rstrip()}" for part in parts]
    return (
        "\n\n".join(
            ["=== summary ===\n" + "\n".join(summary), *sections, f"=== tools ===\n{tools}"]
        )
        + "\n"
    )


def current_surface() -> str:
    """The surface as the code renders it now."""
    return render_surface(prompt_parts(), served_tools())


def surface_problem(rendered: str, committed: str | None) -> str | None:
    """Why the committed file fails the check, or ``None`` when it passes."""
    if len(rendered) > SURFACE_CEILING_CHARS:
        return (
            f"the prompt surface has {len(rendered)} characters, over the ceiling of "
            f"{SURFACE_CEILING_CHARS}; shorten a prompt or tool description, or raise "
            "SURFACE_CEILING_CHARS in a PR that says why"
        )
    if committed is None:
        return f"{SURFACE_FILE} is missing; write it with `{REGENERATE_COMMAND}`"
    if rendered != committed:
        return (
            f"the prompt surface differs from {SURFACE_FILE}; if the change is intended, "
            f"run `{REGENERATE_COMMAND}` from engine/ and commit the file"
        )
    return None
