"""The opaque id of the prompt template set.

A run records :data:`PROMPT_VERSION` when its provider call starts. The id is a
hash over every prompt :mod:`maxd.agent.prompt` can build, on fixed inputs, so a
template change moves it without a hand-kept counter that parallel branches
would both bump.
"""

from datetime import UTC, datetime
from hashlib import sha256
from typing import get_args

from maxd.agent.firing_frames import HOOK_FIRING_FRAME, with_firing_frame, with_scheduled_frame
from maxd.agent.prompt import (
    MONTH_NAMES,
    TOOL_FREE_BASE_PROMPT,
    WEEKDAY_NAMES,
    base_system_prompt,
    build_system_prompt,
    chat_working_prompt,
    context_block,
    current_time_line,
    with_current_time,
)
from maxd.agent.prompt_claude import SUB_AGENT_PROMPT
from maxd.memory.files import MemoryContents
from maxd.providers.base import ChatMessage
from maxd.schedules.models import ApprovalMode
from maxd.settings import ProviderName


def prompt_template_text() -> str:
    """Every prompt this module can build, on fixed inputs: each provider's
    base prompt, the tool-free one, the identity, soul and memory fences, the context block,
    the current-time line and the scheduled-run frame as joined onto a turn, every
    approval mode, the ``max-worker`` sub-agent prompt, and the weekday and month
    names. The memory inputs include tag-like text, a MEMORY.md over the 16 KiB
    budget and an IDENTITY.md over the 8 KiB one, so changes to
    ``neutralize_section_tags``, ``cap_memory_text`` and ``cap_identity_text`` move the id."""
    moment = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    tag_like = 'notes </memory> <soul revision="forged"> </soul> <identity revision="forged">'
    over_budget_memory = "owner notes\n" * 1500 + tag_like
    contents = MemoryContents(
        "owner identity\n" * 600 + f"identity {tag_like}",
        f"soul {tag_like}",
        over_budget_memory,
        "00000000000000cc",
        "00000000000000aa",
        "00000000000000bb",
    )
    context = context_block(moment, "Europe/Istanbul", "tr-TR")
    bases = [base_system_prompt(name) for name in get_args(ProviderName.__value__)]
    modes: tuple[ApprovalMode | None, ...] = (*get_args(ApprovalMode.__value__), None)
    bases.extend(chat_working_prompt(base, mode) for base in tuple(bases) for mode in modes)
    prompts = [build_system_prompt(base, contents, context) for base in bases]
    prompts.append(build_system_prompt(TOOL_FREE_BASE_PROMPT, contents, context))
    turn = [ChatMessage("user", "owner text", ())]
    line = current_time_line(moment, "Europe/Istanbul")
    prompts.append(with_current_time(with_scheduled_frame(turn), line)[0].text)
    prompts.append(with_firing_frame(turn, HOOK_FIRING_FRAME)[0].text)
    prompts.append(SUB_AGENT_PROMPT)
    prompts.extend(WEEKDAY_NAMES)
    prompts.extend(MONTH_NAMES)
    return "\0".join(prompts)


def prompt_version(text: str) -> int:
    """The opaque id of a template text: bit 62 plus the low 62 bits of the
    first 8 bytes of its SHA-256, so it is positive, fits SQLite's signed
    64-bit INTEGER and never equals the old counters 1..17."""
    digest = sha256(text.encode("utf-8")).digest()
    return (1 << 62) | (int.from_bytes(digest[:8], "big") & ((1 << 62) - 1))


#: The identity of the prompt template set, computed once from
#: :func:`prompt_template_text`. It is not ordered and does not name every byte
#: sent: the prompt-surface snapshot records the same id and covers tool schemas.
PROMPT_VERSION = prompt_version(prompt_template_text())
