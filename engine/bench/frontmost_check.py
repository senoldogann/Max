"""Check live frontmost-app reading natively on the Mac (task 164).

One long-running process, like maxd: the main thread runs asyncio (no
Cocoa run loop) and every desktop call runs on DesktopService's single
"desktop" worker thread. That is the setup where
NSWorkspace.frontmostApplication() used to stay frozen at its first
answer, so the self-control guard and the target check read a stale app.

Run from engine/ in an unlocked Mac session where the terminal already
has Accessibility and Screen Recording, TextEdit has a document with
some text open, and Max is running:

    uv run python bench/frontmost_check.py

The script prompts at each step; bring the named app forward yourself,
then press Enter. It expects, in order:

1. TextEdit frontmost: identify and look report com.apple.TextEdit.
2. Max frontmost: identify reports Max (live, not the frozen TextEdit),
   clicking the TextEdit reference from step 1 brings TextEdit forward
   and goes through (task 208), and the focus restore puts Max back.
3. TextEdit frontmost again: a fresh look, and the click goes through
   without activating anything.

The only native input is a click in the TextEdit text area, which just
places the cursor. Exit code 0 and a final PASS line mean all three
held; anything else prints FAIL with what was seen instead.
"""

import asyncio
import re
import sys
from pathlib import Path
from tempfile import gettempdir
from time import monotonic

from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import MAX_BUNDLE_IDS, DesktopService

_TEXTEDIT = "com.apple.TextEdit"


async def _prompt(text: str) -> None:
    await asyncio.to_thread(input, text)


def _textarea_ref(view: str) -> str:
    for line in view.splitlines():
        if "textarea" in line:
            match = re.search(r"\[(a[0-9]+)\]", line)
            if match:
                return match.group(1)
    raise SystemExit("FAIL: no textarea reference in the TextEdit view; open a document first.")


async def _look_at_textedit(service: DesktopService) -> Step:
    front = await service.identify(None)
    print(f"front app: {front}")
    if front != _TEXTEDIT:
        raise SystemExit(f"FAIL: expected TextEdit frontmost, identify said {front}.")
    view = await service.look(None, None, str)
    print(view.splitlines()[0])
    return Step(action="click", ref=_textarea_ref(view))


async def check() -> None:
    service = DesktopService(MacDriver(Path(gettempdir()) / "max-bench-data"), monotonic)
    try:
        await _prompt("Bring TextEdit forward (document with text open), then press Enter. ")
        step = await _look_at_textedit(service)
        target = service.resolve(step, None)

        await _prompt("Bring Max forward, then press Enter. ")
        front = await service.identify(None)
        print(f"front app: {front}")
        if front not in MAX_BUNDLE_IDS:
            raise SystemExit(
                f"FAIL: Max is frontmost but identify said {front}; the reading is stale."
            )
        await service.apply(target, step)
        restored = await service.restore_focus()
        if restored != front:
            raise SystemExit(f"FAIL: expected {front} back in front, restore said {restored}.")
        print(f"click went through in TextEdit; {restored} is in front again.")

        await _prompt("Bring TextEdit forward again, then press Enter. ")
        step = await _look_at_textedit(service)
        await service.apply(service.resolve(step, None), step)
        print("click went through in TextEdit.")
    finally:
        await service.close()
    print("PASS: frontmost reading is live and input works while Max is in front.")


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("Run this on the Mac.")
    asyncio.run(check())


if __name__ == "__main__":
    main()
