#!/usr/bin/env python3
"""Rename the screen tour's exported attachments to their page names.

`xcrun xcresulttool export attachments` writes `manifest.json` and one file per
attachment, each under a name of its own (a UUID and the attachment's file
name). The tour names every screenshot `<page>-<appearance>-<language>`; this
script copies each PNG to `<suggestedHumanReadableName>.png` in the tour's
folder, and prints one line per kept page.

Usage: mac-screen-tour-export.py <manifest.json> <exported folder> <tour folder>
"""

import json
import os
import shutil
import sys


def main(argv):
    if len(argv) != 4:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    manifest_path, exported, tour_dir = argv[1:]
    with open(manifest_path, encoding="utf-8") as handle:
        manifest = json.load(handle)
    tests = manifest.get("tests", [])
    kept, missing = 0, 0
    names = set()
    os.makedirs(tour_dir, exist_ok=True)
    for test in tests:
        for attachment in test.get("attachments", []):
            exported_name = attachment.get("exportedFileName", "")
            suggested = attachment.get("suggestedHumanReadableName", "")
            if not exported_name or not suggested:
                missing += 1
                continue
            source = os.path.join(exported, exported_name)
            if not os.path.isfile(source):
                missing += 1
                continue
            if not suggested.lower().endswith(".png"):
                suggested += ".png"
            if suggested in names:
                print(f"duplicate screenshot name: {suggested}", file=sys.stderr)
                return 1
            names.add(suggested)
            shutil.copyfile(source, os.path.join(tour_dir, suggested))
            print(suggested)
            kept += 1
    print(f"kept {kept} screenshot(s) in {tour_dir}; {missing} attachment(s) had no exported file")
    return 0 if kept else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
