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
import re
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from maxd.agent.firing_frames import HOOK_FIRING_FRAME, with_firing_frame, with_scheduled_frame
from maxd.agent.prompt import (
    TOOL_FREE_BASE_PROMPT,
    base_system_prompt,
    build_system_prompt,
    chat_working_prompt,
    context_block,
)
from maxd.agent.prompt_claude import SUB_AGENT_PROMPT
from maxd.agent.prompt_version import PROMPT_VERSION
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
#: The prompt-surface file recording the opaque ``PROMPT_VERSION`` id.
PROMPT_VERSION_FILE = "prompt-version.txt"
#: How to write the files again after an intended change.
REGENERATE_COMMAND = "uv run python scripts/generate_prompt_surface.py"
#: The budget directory under ``engine/``: ``base.txt`` holds the starting
#: ceiling, every other ``<task>-<slug>.txt`` one signed delta and its reason.
SURFACE_BUDGET_DIR = Path(__file__).resolve().parents[3] / "surface-budget"
_BUDGET_LINE = re.compile(r"^([+-])(\d+) task (\d+): (.+)$")
_BUDGET_FILE = re.compile(r"^(\d+)-[a-z0-9]+(?:-[a-z0-9]+)*\.txt$")
_BASE_LINE = re.compile(r"^[0-9]+$")


def _parse_base(name: str, content: str) -> int:
    lines = content.splitlines()
    if len(lines) != 1 or _BASE_LINE.fullmatch(lines[0]) is None:
        raise ValueError(f"{name}: expected one positive integer, got {content!r}")
    base = int(lines[0])
    if base <= 0:
        raise ValueError(f"{name}: base must be above 0, got {base}")
    return base


def _parse_raise(name: str, content: str) -> int:
    lines = content.splitlines()
    if len(lines) != 1:
        raise ValueError(f"{name}: expected one line, got {len(lines)}")
    match = _BUDGET_LINE.fullmatch(lines[0])
    if match is None:
        raise ValueError(
            f"{name}: bad line {lines[0]!r}; expected "
            "+<chars> task <id>: <reason> or -<chars> task <id>: <reason>"
        )
    sign, amount, task, reason = match.groups()
    if not reason.strip():
        raise ValueError(f"{name}: the reason is empty")
    file_match = _BUDGET_FILE.fullmatch(name)
    if file_match is None or file_match.group(1) != task:
        raise ValueError(f"{name}: file name must be <task>-<slug>.txt for task {task}")
    delta = int(amount)
    if delta == 0:
        raise ValueError(f"{name}: a zero delta changes nothing; remove the file")
    return delta if sign == "+" else -delta


def parse_surface_budget(files: Sequence[tuple[str, str]]) -> int:
    """The ceiling from budget file ``(name, content)`` pairs: ``base.txt``
    holds the base integer, every other file a signed delta and a non-empty
    reason. Raises ``ValueError`` naming the file on a bad line, a malformed
    name, a zero delta or a second file for one task, on a missing or extra
    base, and when the total is not above 0."""
    base_files = [(name, content) for name, content in files if name == "base.txt"]
    if not base_files:
        raise ValueError("surface budget: missing base.txt; exactly one base is required")
    if len(base_files) > 1:
        raise ValueError("surface budget: extra base.txt; exactly one base is allowed")
    base_name, base_content = base_files[0]
    total = _parse_base(base_name, base_content)
    tasks: dict[str, str] = {}
    for name, content in files:
        if name == "base.txt":
            continue
        total += _parse_raise(name, content)
        task = name.split("-", 1)[0]
        if task in tasks:
            raise ValueError(f"{name}: task {task} already has {tasks[task]}; one file per task")
        tasks[task] = name
    if total <= 0:
        raise ValueError(f"{base_name}: surface budget total {total} is not above 0")
    return total


def read_surface_budget(directory: Path) -> int:
    """Read every entry in ``directory`` and parse its ceiling. Any entry that is
    not a file is refused, and every file name goes through the parser's name
    check, so a budget file with the wrong name fails instead of being skipped."""
    entries = sorted(directory.iterdir())
    for path in entries:
        if not path.is_file():
            raise ValueError(f"{path.name}: surface budget entries must be files")
    files = tuple((path.name, path.read_text(encoding="utf-8")) for path in entries)
    return parse_surface_budget(files)


#: The most characters one run may send as its system prompt and tool schemas.
#: Raise it only in a PR that says why, by adding a file under
#: ``engine/surface-budget/`` with the reason; a reduction is a file with a
#: negative delta. Every character is sent on every run.
SURFACE_CEILING_CHARS = read_surface_budget(SURFACE_BUDGET_DIR)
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
            MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR),
            gate,
            settings.data_dir,
            settings.database_path,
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
    hook = with_firing_frame([ChatMessage("user", "Check the inbox")], HOOK_FIRING_FRAME)[0].text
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
        # The one sub-agent type a claude-subscription run may start (task 547); it is
        # sent Max's tools as well, so the ceiling counts it with them.
        PromptPart("max-worker", SUB_AGENT_PROMPT, True),
        PromptPart("browser-search", fixed_system_prompt(base_system_prompt("opencode-go")), True),
        PromptPart("opencode-go-chat", GO_CHAT_PROMPT, False),
        PromptPart("opencode-go-public-read", GO_PUBLIC_PROMPT, True, frozenset({"web_fetch"})),
        PromptPart("tool-free", fixed_system_prompt(TOOL_FREE_BASE_PROMPT), False),
        PromptPart("scheduled-frame", scheduled, False),
        PromptPart("hook-frame", hook, False),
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
    """The surface as file name to content: one file per prompt, one per tool,
    and the recorded prompt version id."""
    files = {f"prompt-{part.name}.txt": part.text.rstrip() + "\n" for part in parts}
    files[PROMPT_VERSION_FILE] = f"{PROMPT_VERSION}\n"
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
            "add a file under engine/surface-budget/ in a PR that says why"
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
