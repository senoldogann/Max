"""Keep just the numeric cadence report from a successful xcresult export."""

import json
import sys
from pathlib import Path


def main():
    exports, output = map(Path, sys.argv[1:3])
    platform = sys.argv[3]
    matches = []
    for manifest in exports.glob("*/manifest.json"):
        for test in json.loads(manifest.read_text()).get("tests", []):
            for entry in test.get("attachments", []):
                if entry.get("suggestedHumanReadableName", "").removesuffix(".json") == "chat-cadence":
                    name = entry["exportedFileName"]
                    if Path(name).name != name or name in {"", ".", ".."}:
                        raise SystemExit("invalid cadence attachment name")
                    source = manifest.parent / name
                    if source.is_symlink() or source.stat().st_size > 8192:
                        raise SystemExit("invalid cadence attachment")
                    matches.append(json.loads(source.read_text()))
    if len(matches) != 1:
        raise SystemExit("expected exactly one cadence attachment")
    report = matches[0]
    if set(report) != {"schema", "platform", "samples", "scroll"} or (
        report["schema"] != 1 or report["platform"] != platform
    ):
        raise SystemExit("invalid cadence report")
    if [row["scenario"] for row in report["samples"]] != ["short", "browser", "approval"]:
        raise SystemExit("cadence report is missing a scenario")
    numeric = {"firstFeedbackMilliseconds", "visibleRows", "visibleBubbles"}
    for row in report["samples"]:
        if set(row) != numeric | {"scenario"} or any(
            type(row[key]) is not int or row[key] < 0 for key in numeric
        ):
            raise SystemExit("invalid cadence sample")
    scroll = report["scroll"]
    retained = scroll["retained"]
    if (
        type(retained) is not bool or type(scroll["beforeY"]) is not int
        or set(scroll) != ({"beforeY", "retained", "afterY"} if retained else {"beforeY", "retained"})
        or (retained and type(scroll["afterY"]) is not int)
    ):
        raise SystemExit("invalid cadence scroll sample")
    output.mkdir(parents=True, exist_ok=True)
    (output / f"chat-cadence-{platform}.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
