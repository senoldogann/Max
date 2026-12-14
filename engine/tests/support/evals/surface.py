"""The prompt surface: what Max tells the model, rendered as checked-in files.

One file per system prompt and per tool under ``tests/evals/prompt_surface/``,
so two pull requests that each change a different prompt or tool do not
conflict, and no file carries a character count that every change rewrites:
counts live in the failure message instead. The owner's facts (date, time
zone, locale) are fixed and SOUL.md and MEMORY.md are the shipped templates,
so the same code renders the same text on any machine.
``tests/evals/test_prompt_surface.py`` fails when the rendering differs from
the committed files, a file is extra or missing, or the characters one run
actually sends grow past :data:`SURFACE_CEILING_CHARS`; regenerate with
:data:`REGENERATE_COMMAND` in the same pull request so a review reads every
change to what the model is told as a diff. Ported from Dot's
``dotagent/evals/prompt_surface.py``.
"""

import json
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from maxd.agent.prompt import (
    TOOL_FREE_BASE_PROMPT,
    base_system_prompt,
    build_system_prompt,
    chat_working_prompt,
    context_block,
    with_scheduled_frame,
)
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import ToolSpec
from maxd.api.go_run import GO_CHAT_PROMPT, GO_PUBLIC_PROMPT
from maxd.api.idea_generation import SYSTEM_PROMPT as IDEA_SYSTEM_PROMPT
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopService
from maxd.json_types import JsonObject
from maxd.main import tool_registry
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.consolidation import PROMPT as CONSOLIDATION_PROMPT
from maxd.memory.consolidation import SYSTEM_PROMPT as CONSOLIDATION_SYSTEM_PROMPT
from maxd.providers.base import ChatMessage
from maxd.settings import Settings
from support.gates import FullAutoGate

#: The checked-in rendering, relative to ``engine/``: one file per prompt and tool.
SURFACE_DIR = Path("tests") / "evals" / "prompt_surface"
#: How to write the files again after an intended change.
REGENERATE_COMMAND = "uv run python scripts/generate_prompt_surface.py"
#: The most characters one run may send as its system prompt and tool schemas.
#: Raise it only in a PR that says why: every character is sent on every run.
#: 40,500 since task 576's request_secret joined task 560's three extension
#: tools: after shortening both features' descriptions the run sends 40,228,
#: and cutting the remaining 1,228 would drop guidance the owner relies on
#: (never ask for a secret in chat; the extension persistence approval).
#: 41,700 since the attachments branch (task 248, read_attachment) merged
#: main's browser_action tools: the union sends 41,655, and neither side's
#: guidance can be cut in a merge without dropping reviewed text.
#: 41,900 since task 504's drop-zone upload (browser_upload's drop flag and
#: when to use it) joined main's attachments: the run sends 41,883, and the
#: flag's one-line description is what tells the model a drop zone is not a
#: file input.
#: 42,900 since task 559's present_page and ref-mark screenshot guidance
#: joined main's drop-zone upload: the run sends 42,845, and cutting it would
#: gut present_page's own description (workspace-only, sandboxed, nothing
#: loaded from the network or this Mac).
#: 43,100 since task 338's history-records line joined main's present_page and
#: drop-zone guidance: the run sends 43,033, and the line is what tells the model
#: that earlier tool results come back as digests it can rely on.
#: 44,100 since task 310's fill_secret and vault_list joined main's history-records
#: line, present_page and drop-zone upload: the run sends 44,075, and the two vault
#: descriptions carry the never-see-the-value guidance the fill's safety rests on.
#: 47,100 since task 321's shell_run, shell_poll and shell_kill joined
#: main's 44,100 surface (fill_secret, vault_list and the history-records line):
#: the run sends 47,070, and the shell descriptions carry the review,
#: approval and background-job rules the gate relies on (what runs without a card,
#: what always asks, who owns a job), so neither side's guidance can be cut in
#: this merge without dropping reviewed text.
SURFACE_CEILING_CHARS = 47_100
#: The owner's facts every rendering and every eval case uses.
FIXED_MOMENT = datetime(2026, 12, 12, 6, 30, tzinfo=UTC)
FIXED_ZONE = "Europe/Istanbul"
FIXED_LOCALE = "tr_TR"


@dataclass(frozen=True, slots=True)
class PromptPart:
    """One system prompt of the surface: what kind of run it belongs to, and its text.

    ``with_tools`` says the run is also sent every tool schema, so the ceiling
    counts this prompt and the tools together, as one run sends them."""

    name: str
    text: str
    with_tools: bool
    tool_names: frozenset[str] | None = None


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
        desktop = DesktopService(MacDriver(settings.data_dir), monotonic)
        return tool_registry(settings, browser, desktop, gate, memory).specs


def prompt_parts() -> tuple[PromptPart, ...]:
    """Every system prompt a run can be sent, as the code renders it now.

    The scheduled frame travels in the latest user turn rather than the system
    prompt, and the consolidation and idea prompts belong to their own runs;
    each is rendered the way its run sends it, over the fixed day."""
    context = context_block(FIXED_MOMENT, FIXED_ZONE, FIXED_LOCALE)
    scheduled = with_scheduled_frame([ChatMessage("user", "Check the inbox")])[0].text
    return (
        PromptPart(
            "claude-subscription",
            fixed_system_prompt(base_system_prompt("claude-subscription")),
            True,
        ),
        PromptPart(
            "claude-full-auto",
            fixed_system_prompt(
                chat_working_prompt(base_system_prompt("claude-subscription"), "full_auto")
            ),
            True,
        ),
        PromptPart("browser-search", fixed_system_prompt(base_system_prompt("opencode-go")), True),
        PromptPart("opencode-go-chat", GO_CHAT_PROMPT, False),
        PromptPart("opencode-go-public-read", GO_PUBLIC_PROMPT, True, frozenset({"web_fetch"})),
        PromptPart("tool-free", fixed_system_prompt(TOOL_FREE_BASE_PROMPT), False),
        PromptPart("scheduled-frame", scheduled, False),
        PromptPart(
            "memory-consolidation",
            f"{CONSOLIDATION_SYSTEM_PROMPT}\n\n{CONSOLIDATION_PROMPT}",
            False,
        ),
        PromptPart("idea-generation", f"{IDEA_SYSTEM_PROMPT}\n\n{context}\n", False),
    )


def tool_text(spec: ToolSpec) -> str:
    """One tool's name, description and input schema, in declared property order:
    the schema as the model is sent it, never re-sorted for the snapshot."""
    rendered: JsonObject = {
        "name": spec.name,
        "description": spec.description,
        "input_schema": spec.input_schema,
    }
    return json.dumps(rendered, indent=2, ensure_ascii=False) + "\n"


def surface_files(parts: Sequence[PromptPart], specs: Sequence[ToolSpec]) -> dict[str, str]:
    """The surface as file name to content: one file per prompt, one per tool."""
    files = {f"prompt-{part.name}.txt": part.text.rstrip() + "\n" for part in parts}
    files.update({f"tool-{spec.name}.txt": tool_text(spec) for spec in specs})
    return files


def current_surface_files() -> dict[str, str]:
    """The surface files as the code renders them now."""
    return surface_files(prompt_parts(), served_tools())


def sent_characters(parts: Sequence[PromptPart], specs: Sequence[ToolSpec]) -> int:
    """The most characters one run sends: its system prompt, plus every tool
    schema when the run has tools. Alternative prompts are not summed; no run
    is sent two of them. Tool schemas count as rendered, the text a review
    reads, which is an upper bound on the compact form on the wire."""
    tools = {spec.name: len(tool_text(spec)) for spec in specs}
    return max(
        len(part.text)
        + (
            sum(
                size
                for name, size in tools.items()
                if part.tool_names is None or name in part.tool_names
            )
            if part.with_tools
            else 0
        )
        for part in parts
    )


def surface_problems(
    parts: Sequence[PromptPart],
    specs: Sequence[ToolSpec],
    committed: Mapping[str, str],
) -> tuple[str, ...]:
    """Why the committed files fail the check; empty when they pass.

    The counts a summary header used to carry are stated here, in the failure
    message, so no committed file rewrites them on every change."""
    rendered = surface_files(parts, specs)
    sent = sent_characters(parts, specs)
    problems: list[str] = []
    if sent > SURFACE_CEILING_CHARS:
        problems.append(
            f"one run sends {sent} characters of prompt and tools, over the ceiling "
            f"of {SURFACE_CEILING_CHARS}; shorten a prompt or tool description, or "
            "raise SURFACE_CEILING_CHARS in a PR that says why"
        )
    for name in sorted(rendered.keys() - committed.keys()):
        problems.append(f"{SURFACE_DIR / name} is missing")
    for name in sorted(committed.keys() - rendered.keys()):
        problems.append(f"{SURFACE_DIR / name} is not part of the surface any more")
    for name in sorted(rendered.keys() & committed.keys()):
        if rendered[name] != committed[name]:
            problems.append(
                f"{SURFACE_DIR / name} differs ({len(committed[name])} committed "
                f"characters, {len(rendered[name])} rendered)"
            )
    if problems:
        problems.append(
            f"if the change is intended, run `{REGENERATE_COMMAND}` from engine/ "
            "and commit the files"
        )
    return tuple(problems)


def write_surface(directory: Path, files: Mapping[str, str]) -> None:
    """Write every surface file into ``directory`` and remove stale ones."""
    directory.mkdir(parents=True, exist_ok=True)
    for stale in directory.glob("*.txt"):
        if stale.name not in files:
            stale.unlink()
    for name, text in sorted(files.items()):
        (directory / name).write_text(text, encoding="utf-8")
