"""PROMPT_VERSION moves with the prompt text: a text change without a bump fails here."""

from datetime import UTC, datetime
from hashlib import sha256
from typing import get_args

from maxd.agent.prompt import (
    PROMPT_VERSION,
    SCHEDULED_FIRING_FRAME,
    TOOL_FREE_BASE_PROMPT,
    base_system_prompt,
    build_system_prompt,
    chat_working_prompt,
    context_block,
    current_time_line,
)
from maxd.memory import MemoryContents
from maxd.settings import ProviderName

#: The SHA-256 of the template text of every prompt version, oldest first.
#: Add the next version here in the change that bumps PROMPT_VERSION; never
#: edit a recorded one.
_FINGERPRINTS: dict[int, str] = {
    1: "6a326270bd06dcd4aad915efccf9711a0ec325adbccdc5595dc18a649796bc4a",
    2: "19b7e707bea5a869fb303060b5262f3064dc3e5e858f6db92df0b44bb12c8a82",
    3: "5a7ff52656042e5571cfb4fad66ad5b91d98b38b2b026f15f8b3d4360f53a053",
    4: "d5ba748f5fd5f260dac329a068489b35dd28e24934c8307a82a54f338c0256a6",
    5: "30ddad74c8ac0d53f922cbb3c64dced05542e0af5adb3f5668a3dbf3cde8c4b9",
    6: "d04e199c7780d9246eda8c92bce4e138032c577c321b23c6d4cd4c9ec2920058",
    7: "6e033ec7da35075e22a2c61d116c7a6cbee05f8d1b844452c15d1b188484d677",
    8: "6b09aed2a47734715533b4c2833d9e68dded9979abb7cdedf3cb4805f0bcfc0f",
    9: "0fa864f3cf0c356498a3a4f0ea6c8e7508daf49780b993f9be4b6017bbac7037",
    10: "2a87eb7e3cf5a9818f416d8d6e2c4867a1577a139cfad023f37d6c52ae866823",
    11: "a66d845fed1ec29589d607e453cc227746534ba17835ca9ba5895950c13a5641",
    12: "37d66c1af5ad0b8aec82ec30844172311596f7aaf1a0995e74181c7e96e71163",
    13: "a6e17c49154384c14a4901a43d22549a8338b79d025197c53f6756cb3b16ddac",
    14: "189c8a1494cbde039ecc307371340f8832a58e1963f0d9c37e162cca006d27eb",
    15: "7a7fd0ad1724776b6f60070e065734c96efdf811b96ef9d45f0f829ba37dc12b",
    16: "050e83673058601841c95e151b239b98c9dd9af991713b05a802e1d66db512bf",
    17: "836f885d2228247e8e4963044d5d02ab50ed5acee220863874572c684b7f3236",
    18: "b94832f69e80de3935c3eb2a636fe74d30914cbc252ffbe67d13d815b1fd31d9",
}


def _template_text() -> str:
    """Every prompt this module can build, on fixed inputs: each provider's base
    prompt, the tool-free one, the soul and memory fences, the context block,
    the current-time line and the scheduled-run frame."""
    moment = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    contents = MemoryContents("soul", "memory", "00000000000000aa", "00000000000000bb")
    context = context_block(moment, "Europe/Istanbul", "tr-TR")
    bases = [base_system_prompt(name) for name in get_args(ProviderName.__value__)]
    bases.extend(chat_working_prompt(base, "full_auto") for base in tuple(bases))
    prompts = [build_system_prompt(base, contents, context) for base in bases]
    prompts.append(build_system_prompt(TOOL_FREE_BASE_PROMPT, contents, context))
    prompts.append(current_time_line(moment, "Europe/Istanbul"))
    prompts.append(SCHEDULED_FIRING_FRAME)
    return "\0".join(prompts)


def test_prompt_text_changes_only_with_a_new_prompt_version() -> None:
    fingerprint = sha256(_template_text().encode("utf-8")).hexdigest()
    recorded = _FINGERPRINTS.get(PROMPT_VERSION)
    assert recorded is not None, (
        f"PROMPT_VERSION is {PROMPT_VERSION} but tests/unit/test_prompt_version.py has no "
        f'fingerprint for it. Add {PROMPT_VERSION}: "{fingerprint}" to _FINGERPRINTS.'
    )
    assert fingerprint == recorded, (
        "The system prompt text in maxd/agent/prompt.py changed but PROMPT_VERSION is still "
        f"{PROMPT_VERSION}. Bump PROMPT_VERSION to {PROMPT_VERSION + 1} and add "
        f'{PROMPT_VERSION + 1}: "{fingerprint}" to _FINGERPRINTS in this test.'
    )


def test_prompt_versions_are_recorded_in_order_and_each_text_is_new() -> None:
    assert max(_FINGERPRINTS) == PROMPT_VERSION, (
        "PROMPT_VERSION must be the newest version in _FINGERPRINTS."
    )
    assert sorted(_FINGERPRINTS) == list(range(1, PROMPT_VERSION + 1))
    assert len(set(_FINGERPRINTS.values())) == len(_FINGERPRINTS), (
        "Two prompt versions have the same text: a version bump needs a text change."
    )
