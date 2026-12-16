"""An approval presentation's stored form: JSON out, and back in.

Split from :mod:`maxd.approvals.presentation` (review-424-r2, the
400-line limit): that module builds a card from a resolved target,
this one writes it into the approval row and reads it back, deriving
nothing. A stored presentation that predates title kinds, or is
malformed, reads as absent and the caller derives a card instead.
"""

import unicodedata

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.full_text import FULL_TEXT_LIMIT
from maxd.approvals.summary import clean_label
from maxd.approvals.types import (
    ApprovalDetail,
    ApprovalFullTextRow,
    ApprovalPresentation,
    ApprovalTitleArgs,
    icon_of,
    title_key_of,
)
from maxd.json_types import JsonObject, JsonValue


def title_args_json(args: ApprovalTitleArgs) -> JsonObject:
    return {
        "site": args.site,
        "app": args.app,
        "control": args.control,
        "goal": args.goal,
        "file": args.file,
        "entry": args.entry,
        "username": args.username,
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
        # A calendar write names its item by its whole 200-character title (review-429).
        control=arg("control", 200),
        goal=arg("goal", 100),
        file=arg("file", 40),
        entry=arg("entry", 100),
        username=arg("username", 100),
    )


def presentation_json(presentation: ApprovalPresentation) -> JsonObject:
    return {
        "title_key": presentation.title_key,
        "title_args": title_args_json(presentation.title_args),
        "icon": presentation.icon,
        "details": [
            {
                "label": detail.label,
                "value": detail.value,
                "sensitive": detail.sensitive,
                "kind": detail.kind,
            }
            for detail in presentation.details
        ],
        **({"ask_reason": presentation.ask_reason} if presentation.ask_reason else {}),
        "full_text": [
            {"label": row.label, "value": row.value, "sensitive": row.sensitive}
            for row in presentation.full_text
        ],
    }


def _stored_value(value: str) -> str:
    """A stored detail value read back without collapsing it.

    Rows were cleaned when written; reading them back through
    ``clean_label`` collapsed a shell command's repeated spaces and
    markers into a different command (review-424). Only control and
    formatting characters are dropped, as a guard on old rows, and the
    row stays under the 300 characters it was written under.
    """
    return "".join(char for char in value if unicodedata.category(char)[0] != "C")[:300]


def stored_target(target: JsonObject) -> ToolTarget:
    """The target fields a stored approval row carries."""
    fields = target.get("fields")
    text_length = target.get("text_length")
    return ToolTarget(
        url=f"https://{target['host']}"
        if isinstance(target.get("host"), str) and target["host"]
        else "",
        action=str(target.get("action") or ""),
        role=str(target["role"]) if isinstance(target.get("role"), str) else None,
        name=str(target["name"]) if isinstance(target.get("name"), str) else None,
        app_bundle_id=str(target["bundle_id"])
        if isinstance(target.get("bundle_id"), str)
        else None,
        key=str(target["key"]) if isinstance(target.get("key"), str) else None,
        when=str(target["when"]) if isinstance(target.get("when"), str) else None,
        place=str(target["place"]) if isinstance(target.get("place"), str) else None,
        text="•" * text_length if isinstance(text_length, int) else None,
        fields=tuple(field for field in fields if isinstance(field, str))
        if isinstance(fields, list)
        else (),
        fill_entry_label=str(target["fill_entry_label"])
        if isinstance(target.get("fill_entry_label"), str)
        else None,
        fill_username=str(target["fill_username"])
        if isinstance(target.get("fill_username"), str)
        else None,
        fill_field_ref=str(target["fill_field_ref"])
        if isinstance(target.get("fill_field_ref"), str)
        else None,
        fill_kind=str(target["fill_kind"]) if isinstance(target.get("fill_kind"), str) else None,
        command=str(target["command"]) if isinstance(target.get("command"), str) else None,
        cwd=str(target["cwd"]) if isinstance(target.get("cwd"), str) else None,
    )


def presentation_from_json(raw: JsonValue) -> ApprovalPresentation | None:
    """A stored presentation, or None when the row predates it or is malformed."""
    if not isinstance(raw, dict):
        return None
    # A presentation stored before title kinds existed carries only an
    # engine-worded title; it reads as absent so the caller derives a
    # kind from the stored target instead of showing that sentence.
    if not isinstance(raw.get("title_key"), str):
        return None
    icon = raw.get("icon")
    details = raw.get("details")
    if not isinstance(details, list):
        return None
    rows: list[ApprovalDetail] = []
    # A whole shell command chunks into more rows than a label card:
    # 2,000 characters, each at worst a six-character escape, chunked
    # at 280, plus folder and category, stays under 64 (review-424).
    # A mail draft's body is up to 20,000 characters (task 612) and
    # chunks the same way, so a mail card can carry ~440 rows; 512
    # leaves headroom for the address and subject rows (review-522-r2).
    for detail in details[:512]:
        if not isinstance(detail, dict):
            return None
        label, value = detail.get("label"), detail.get("value")
        if not isinstance(label, str) or not isinstance(value, str):
            return None
        # A row stored before the kind field existed derives it from
        # its label once, here; new rows carry the field (review-424-r3).
        kind = detail.get("kind")
        if kind not in ("detail", "command"):
            kind = "command" if label == "Command" or label.startswith("Command ") else "detail"
        rows.append(
            ApprovalDetail(
                clean_label(label, 40),
                _stored_value(value),
                detail.get("sensitive") is True,
                kind,
            )
        )
    full_text = _full_text_from_json(raw.get("full_text"))
    if full_text is None:
        return None
    return ApprovalPresentation(
        title_key_of(raw.get("title_key")),
        title_args_from_json(raw.get("title_args")),
        icon_of(icon),
        tuple(rows),
        full_text,
        "tainted" if raw.get("ask_reason") == "tainted" else None,
    )


def _full_text_from_json(raw: JsonValue) -> tuple[ApprovalFullTextRow, ...] | None:
    """Stored verbatim rows (task 361), or None when malformed; absent
    on older rows. Values read back verbatim, controls and all (the
    app shows placeholders). Over the bound the presentation reads as
    absent, so no card shows a silently cut text."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        return None
    rows: list[ApprovalFullTextRow] = []
    for row in raw:
        if not isinstance(row, dict):
            return None
        label, value = row.get("label"), row.get("value")
        if not isinstance(label, str) or not isinstance(value, str):
            return None
        if len(value) > FULL_TEXT_LIMIT:
            return None
        rows.append(
            ApprovalFullTextRow(clean_label(label, 40), value, row.get("sensitive") is True)
        )
    return tuple(rows)
