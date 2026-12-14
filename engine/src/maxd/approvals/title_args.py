"""A card title's typed arguments as JSON, and back from stored or wire JSON."""

from maxd.approvals.summary import clean_label
from maxd.approvals.types import ApprovalTitleArgs
from maxd.json_types import JsonObject, JsonValue


def title_args_json(args: ApprovalTitleArgs) -> JsonObject:
    return {
        "site": args.site,
        "app": args.app,
        "control": args.control,
        "goal": args.goal,
        "file": args.file,
    }


def title_args_from_json(raw: JsonValue) -> ApprovalTitleArgs:
    """Typed title arguments from stored or wire JSON; anything malformed
    reads as unnamed, never as a sentence."""
    if not isinstance(raw, dict):
        return ApprovalTitleArgs()

    def arg(key: str, limit: int) -> str:
        value = raw.get(key)
        return clean_label(value, limit) if isinstance(value, str) else ""

    return ApprovalTitleArgs(
        site=arg("site", 254),
        app=arg("app", 160),
        control=arg("control", 100),
        goal=arg("goal", 100),
        file=arg("file", 40),
    )
