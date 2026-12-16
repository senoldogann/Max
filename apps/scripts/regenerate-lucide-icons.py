#!/usr/bin/env python3
"""Rewrite the stroke width of every Lucide SVG in the MaxKit asset catalog.

Usage: regenerate-lucide-icons.py [width]   (default 2.25)

Asset names never change; only the `stroke-width` attribute is rewritten,
so the script is idempotent. It fails if any SVG has no `stroke-width`,
which would mean an asset was added outside the Lucide outline set.
"""

import re
import sys
from pathlib import Path

CATALOG = (
    Path(__file__).resolve().parent.parent
    / "MaxKit/Sources/MaxKit/Resources/Media.xcassets"
)
STROKE_WIDTH = re.compile(r'stroke-width="[^"]*"')


def main() -> int:
    width = sys.argv[1] if len(sys.argv) > 1 else "2.25"
    try:
        if float(width) <= 0:
            raise ValueError
    except ValueError:
        print(f"error: width must be a positive number, got {width!r}", file=sys.stderr)
        return 2
    svgs = sorted(CATALOG.rglob("*.svg"))
    if not svgs:
        print(f"error: no SVGs under {CATALOG}", file=sys.stderr)
        return 1
    missing = [svg for svg in svgs if not STROKE_WIDTH.search(svg.read_text())]
    if missing:
        for svg in missing:
            print(f"error: no stroke-width in {svg.relative_to(CATALOG)}", file=sys.stderr)
        return 1
    changed = 0
    for svg in svgs:
        text = svg.read_text()
        rewritten = STROKE_WIDTH.sub(f'stroke-width="{width}"', text)
        if rewritten != text:
            svg.write_text(rewritten)
            changed += 1
    print(f"stroke-width {width}: {changed} of {len(svgs)} SVGs rewritten")
    return 0


if __name__ == "__main__":
    sys.exit(main())
