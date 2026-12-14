"""Copy only Task 600 JSON samples out of an exported xcresult manifest."""

import argparse
import json
import re
from pathlib import Path

NAME = re.compile(
    r"reply-timing-(mac|ios)-(short|approval|browser|long)-(bottom|above)-[123]"
    r"-(normal-motion|reduce-motion)\.json\Z"
)
# xcresulttool appends "_<index>_<UUID>" to a suggested attachment name.
EXPORT_SUFFIX = re.compile(r"_\d+_[0-9A-F]{8}(-[0-9A-F]{4}){3}-[0-9A-F]{12}(?=\.json\Z)")


def export(source: Path, destination: Path) -> int:
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    destination.mkdir(parents=True, exist_ok=True)
    count = 0
    # `xcresulttool export attachments` writes a list with one entry per test.
    for test in manifest:
        for attachment in test.get("attachments", []):
            name = attachment.get("suggestedHumanReadableName", "")
            if not name.endswith(".json"):
                name += ".json"
            name = EXPORT_SUFFIX.sub("", name)
            if not NAME.fullmatch(name):
                continue
            exported_name = attachment["exportedFileName"]
            if Path(exported_name).name != exported_name:
                raise ValueError(f"attachment must be a basename: {exported_name!r}")
            payload = json.loads((source / exported_name).read_text(encoding="utf-8"))
            if payload.get("schema") != 1:
                raise ValueError(f"wrong reply timing schema in {name}")
            target = destination / name
            rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
            with target.open("x", encoding="utf-8") as output:
                output.write(rendered)
            print(f"REPLY_TIMING {name} {json.dumps(payload, separators=(',', ':'))}")
            count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("exported", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("count", type=int)
    args = parser.parse_args()
    count = export(args.exported, args.destination)
    if count != args.count:
        parser.exit(1, f"reply timing: expected {args.count} samples, got {count}\n")


if __name__ == "__main__":
    main()
