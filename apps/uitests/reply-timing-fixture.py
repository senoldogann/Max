"""Generate disposable Task 600 chats and scripted turns; never use a real profile."""

import argparse
import json
from pathlib import Path
from typing import Any

from maxd.providers.scripted import load_script
from maxd.settings import Settings
from maxd.store import ConversationStore

CASES = ("short", "approval", "browser", "long")
FIXTURES = Path(__file__).parent / "fixtures"
SEED_ROWS = 12


def load_turn(name: str) -> list[dict[str, Any]]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))["turns"][0]


def scenario(case: str) -> tuple[list[dict[str, Any]], str]:
    if case == "short":
        steps = load_turn("chat-reply.json")
        return steps, steps[0]["text"].split(":")[0]
    if case == "approval":
        steps = load_turn("approvals.json")
        return steps, steps[0]["allowed_text"].split(":")[0]
    steps = load_turn("long-reply.json")
    if case == "browser":
        steps = [
            {
                "type": "tool_call",
                "name": "browser_navigate",
                "id": "cadence-browser",
                "arguments": {"url": "https://fixture.invalid/cadence"},
            },
            {"type": "wait", "milliseconds": 2000},
            {
                "type": "tool_result",
                "id": "cadence-browser",
                "text": "Scripted status only.",
            },
            *steps,
        ]
    return steps, "birinci birinci"


def prepare(data: Path, case: str, reduce_control: bool) -> dict[str, Any]:
    # Refuse reuse of any nonempty directory. Shell provides a fresh mktemp directory.
    if not data.is_dir() or any(data.iterdir()):
        raise ValueError("reply timing requires an empty temporary data directory")
    steps, reply_key = scenario(case)
    cases = [("bottom", n) for n in range(1, 4)] + [("above", n) for n in range(1, 4)]
    if reduce_control:
        cases = [("bottom", 1)]
    script = data / "reply-timing.json"
    script.write_text(json.dumps({"turns": [steps for _ in cases]}), encoding="utf-8")
    load_script(script)
    store = ConversationStore(Settings(data_dir=data).database_path)
    samples = []
    # The first measured chat is newest on startup. History has the same
    # shape and lengths; synthetic identifiers differ to disambiguate lazy rows.
    for index in reversed(range(len(cases))):
        mode, repeat = cases[index]
        key = f"CADENCE-{index + 1:02d}"
        title = f"Reply timing {key}"
        conversation = store.create_conversation(title)
        if case == "approval":
            store.update_conversation(conversation.id, None, "ask_risky")
        for row in range(1, SEED_ROWS + 1):
            store.add_message(conversation.id, "user", f"Fixture prompt {row:02d}")
            text = f"{key}-ROW-{row:02d} " + "A stable older line of fixture text. " * 4
            store.add_message(conversation.id, "assistant", text.strip())
        samples.append(
            {
                "chatID": conversation.id,
                "title": title,
                "historyKey": key,
                "mode": mode,
                "repetition": repeat,
            }
        )
    return {
        "scenario": case,
        "replyKey": reply_key,
        "reduceMotion": reduce_control,
        "samples": list(reversed(samples)),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--reduce-motion-control", action="store_true")
    args = parser.parse_args()
    if args.reduce_motion_control and args.case != "long":
        parser.error("use the untouched long case for the Reduce Motion control")
    print(json.dumps(prepare(args.data, args.case, args.reduce_motion_control)))


if __name__ == "__main__":
    main()
