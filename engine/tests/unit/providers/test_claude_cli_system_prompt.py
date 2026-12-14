"""The system prompt reaches the CLI as a private file, never on argv."""

import asyncio
import json
import sys
from pathlib import Path
from typing import cast

from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, Done, ProviderEvent, Usage
from maxd.providers.claude_cli import ClaudeSubscriptionProvider

_PROMPT = "You are Max. SOUL and MEMORY live here."


def test_system_prompt_travels_in_a_0600_file_deleted_after_the_run(tmp_path: Path) -> None:
    record = tmp_path / "record.json"
    executable = tmp_path / "fake-claude"
    executable.write_text(
        f"#!{sys.executable}\n"
        "import json, stat, sys\n"
        "from pathlib import Path\n"
        "argv = sys.argv[1:]\n"
        "if argv == ['--version']:\n"
        "    print('2.1.337 (Claude Code)')\n"
        "    sys.exit(0)\n"
        "prompt_file = Path(argv[argv.index('--system-prompt-file') + 1])\n"
        f"Path({str(record)!r}).write_text(json.dumps({{\n"
        "    'argv': argv,\n"
        "    'prompt': prompt_file.read_text(encoding='utf-8'),\n"
        "    'mode': stat.S_IMODE(prompt_file.stat().st_mode),\n"
        "    'prompt_file': str(prompt_file),\n"
        "}), encoding='utf-8')\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'type': 'result', 'is_error': False, 'usage': {}}))\n",
        encoding="utf-8",
    )
    executable.chmod(0o700)
    provider = ClaudeSubscriptionProvider(executable, tmp_path)

    async def collect() -> list[ProviderEvent]:
        events = provider.stream([ChatMessage("user", "hi")], _PROMPT, None, CLI_DEFAULT)
        return [event async for event in events]

    assert asyncio.run(collect()) == [Usage(0, 0), Done()]
    seen = cast(dict[str, object], json.loads(record.read_text(encoding="utf-8")))
    assert seen["prompt"] == _PROMPT
    assert seen["mode"] == 0o600
    argv = cast(list[str], seen["argv"])
    assert "--system-prompt" not in argv
    assert all(_PROMPT not in argument for argument in argv)
    assert not Path(cast(str, seen["prompt_file"])).exists()
