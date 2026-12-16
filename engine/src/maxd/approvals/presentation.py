"""The approval card's title kind, icon and detail rows, per gated tool.

One pure function per gated tool builds the presentation from the resolved
target's real arguments. The title is a closed kind plus typed arguments;
the apps word the question in the owner's language, so no engine-written
sentence becomes the headline. Nothing the model wrote becomes a label:
element names and field names arrive already resolved by the browser or
desktop layer and are cleaned and bounded here, typed text is masked to
its length, and form fields contribute their names only, never their values.
A memory write is the exception: the owner approves the text itself, so its
card shows that text, or a short diff for a rewrite, bounded. A goal or
schedule write is the other: its card shows the text that will be stored,
and a tainted write whose text does not fit the card whole is refused
before the gate (``maxd.approvals.card_fit``, task 319). The stored
form (JSON out and back) lives in :mod:`maxd.approvals.presentation_wire`
(review-424-r2, the 400-line limit); its two entry points re-export here.
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.card_fit import EXCERPT_LIMIT, joined_lines
from maxd.approvals.card_rows import category_row as _category
from maxd.approvals.card_rows import command_rows as _command_rows
from maxd.approvals.card_rows import row as _row
from maxd.approvals.card_rows import rows as _rows
from maxd.approvals.card_rows import site_icon as _site_icon
from maxd.approvals.clipboard_card import clipboard_presentation
from maxd.approvals.file_card import file_presentation
from maxd.approvals.fill_card import fill_secret_card
from maxd.approvals.full_text import full_text_value
from maxd.approvals.message_card import message_presentation, messages_read_presentation
from maxd.approvals.presentation_mail import mail_presentation
from maxd.approvals.presentation_wire import presentation_from_json as presentation_from_json
from maxd.approvals.presentation_wire import presentation_json as presentation_json
from maxd.approvals.schedule_card import schedule_card
from maxd.approvals.summary import clean_label, display_host, display_origin
from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalDetail,
    ApprovalFullTextRow,
    ApprovalIcon,
    ApprovalPresentation,
    ApprovalTitleArgs,
    ApprovalTitleKey,
)
from maxd.json_types import JsonObject
from maxd.memory.diff import LineCounts, change_counts

_MAIL_BUNDLES = frozenset({"com.apple.mail", "com.apple.mobilesms"})
_SETTINGS_BUNDLES = frozenset({"com.apple.systempreferences", "com.apple.settings"})


def _typed_text(target: ToolTarget) -> ApprovalDetail | None:
    if target.text is None:
        return None
    return ApprovalDetail("Typed text", f"•••••••• ({len(target.text)} characters)", True)


def _browser(
    category: ApprovalCategory, target: ToolTarget, key: ApprovalTitleKey
) -> ApprovalPresentation:
    host = display_host(target.url)
    name = clean_label(target.name, 100)
    action = clean_label(target.action, 32)
    fields = [clean_label(field, 80) for field in target.fields[:20]]
    return ApprovalPresentation(
        key,
        ApprovalTitleArgs(site=host, control=name),
        _site_icon(host),
        _rows(
            _row("Site", host),
            _row("Action", action),
            _row("Button" if clean_label(target.role, 32) == "button" else "Control", name),
            _row("Form fields", ", ".join(field for field in fields if field)),
            _row("Key", clean_label(target.key, 40)),
            _typed_text(target),
            _category(category),
        ),
    )


def _upload(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    """Giving a page files: the card names every file in full.

    The name carries each file's resolved path and its size; paths are
    capped at 280 characters before they reach the gate, so 300 keeps the
    whole row, size included, where the stored rows are cut. A drop on a
    drop zone (task 504) adds a Control row naming the zone and reads
    "drop": for a file input the input is implied by the site, for a drop
    area the owner must see where the files go. A file the run
    downloaded also names where it came from (task 398), one row per
    distinct origin, so the owner sees both sites when they differ; an
    origin Max does not know reads as unknown, never as the Site row.
    """
    host = display_host(target.url)
    return ApprovalPresentation(
        "browser_use_control",
        ApprovalTitleArgs(site=host),
        _site_icon(host),
        _rows(
            # The origin, not the bare host: scheme and a non-default port
            # are part of which site receives the file (task 327).
            _row("Site", display_origin(target.url)),
            *(
                _row(
                    "Downloaded from",
                    clean_label(display_origin(source) or source, 300)
                    if source
                    else "unknown site",
                )
                for source in target.downloaded_from
            ),
            _row("Action", "drop" if target.drop_target else "upload"),
            _row(
                "Control",
                clean_label(target.drop_target, 100)
                or (clean_label(target.role, 80) if "chooser" in (target.role or "") else ""),
            ),
            _row("Files", clean_label(target.name, 300)),
            _category(category),
        ),
    )


def _desktop(category: ApprovalCategory, target: ToolTarget, look: bool) -> ApprovalPresentation:
    bundle = clean_label(target.app_bundle_id, 160)
    name = clean_label(target.name, 100)
    action = clean_label(target.action, 32) or "act"
    icon: ApprovalIcon = "desktop"
    if bundle.casefold() in _MAIL_BUNDLES:
        icon = "mail"
    elif bundle.casefold() in _SETTINGS_BUNDLES or category == "system_settings":
        icon = "settings"
    key: ApprovalTitleKey = "desktop_read_app" if look else "desktop_control_app"
    if not look and icon == "settings":
        key = "settings_change"
    if not look and target.tainted:
        # Only the card shows the full resolved input. The generic kind offers
        # Open/Deny rather than approval from a notification summary.
        key = "generic"
    # An open or focus step names an app, not a control: the card shows
    # the app's name beside its bundle ID, and the title names no control
    # (task 323 rounds 2 and 3).
    app_step = action in ("open", "focus") and bool(name)
    return ApprovalPresentation(
        key,
        ApprovalTitleArgs(app=bundle, control="" if app_step else name),
        icon,
        _rows(
            _row("App", f"{name} ({bundle})" if app_step else bundle),
            _row("Action", action),
            _row("Control", "" if app_step else target.reviewed_menu or name),
            _row(
                "Target",
                clean_label(target.desktop_destination[1], 100)
                if target.desktop_destination
                else "",
            ),
            _row("Key", clean_label(target.key, 40)),
            _typed_text(target)
            if target.reviewed_text is None
            else _row("Typed text", target.reviewed_text),
            _row("Status", "Known secrets are hidden.") if target.text_was_redacted else None,
            _category(category),
        ),
    )


def _excerpt(text: str) -> str:
    """Text for a card row, cleaned and cut to ``EXCERPT_LIMIT`` with an ellipsis."""
    flat = clean_label(text, EXCERPT_LIMIT + 1)
    return flat if len(flat) <= EXCERPT_LIMIT else flat[: EXCERPT_LIMIT - 1] + "…"


def _full_text_row(label: str, value: str) -> ApprovalFullTextRow | None:
    return ApprovalFullTextRow(label, value) if value else None


def _memory_text(
    target: ToolTarget,
) -> tuple[tuple[ApprovalDetail | None, ...], tuple[ApprovalFullTextRow, ...]]:
    """What the owner approves: appended text, or a rewrite's added and
    removed lines. Details keep today's excerpt; the same text rides
    verbatim in ``full_text`` (task 361) for a declaring client. Over
    the row bound it is refused before the gate, never cut here."""
    change = target.change
    if change is None:
        text = target.text
        if text is None:
            return (), ()
        whole = _full_text_row("Text", text)
        return (_row("Text", _excerpt(text)),), (whole,) if whole else ()
    if isinstance(change, LineCounts):
        return (_row("Change", change_counts(change)),), ()
    whole = tuple(
        row
        for row in (
            _full_text_row("Adds", full_text_value(change.added)),
            _full_text_row("Removes", full_text_value(change.removed)),
        )
        if row is not None
    )
    return (
        _row("Change", change_counts(change)),
        _row("Adds", _excerpt(joined_lines(change.added))),
        _row("Removes", _excerpt(joined_lines(change.removed))),
    ), whole


def _memory(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    file = "SOUL.md" if target.name == "soul" else "MEMORY.md"
    key: ApprovalTitleKey = "memory_append" if target.action == "memory_append" else "memory_edit"
    # A forget shows key and count only; the card is stored.
    count = len(target.forgotten)
    forgotten = (
        _row(
            "Forget",
            f"{', '.join(clean_label(k, 40) for k in target.forgotten)} "
            f"({count} {'entry' if count == 1 else 'entries'})",
        )
        if count
        else None
    )
    text_rows, full_text = _memory_text(target)
    return ApprovalPresentation(
        key,
        ApprovalTitleArgs(file=file),
        "memory",
        _rows(
            _row("File", file),
            _row("Action", clean_label(target.action, 32)),
            forgotten,
            *text_rows,
            _category(category),
        ),
        full_text,
    )


def _shell(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    """A shell command's card: the command itself, whole.

    The owner approves the command, so it is shown in full, chunked
    across rows under the stored-row limit; the tool caps its length so
    the chunks always fit. The title stays generic until the apps word
    a shell title (task 320's category brings its own card words).
    """
    return ApprovalPresentation(
        "generic",
        ApprovalTitleArgs(),
        "generic",
        _rows(
            *_command_rows("Command", target.command),
            _row("Folder", clean_label(target.cwd, EXCERPT_LIMIT)),
            _category(category),
        ),
    )


def _apple_script(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    """A script's card (task 324): language and script, whole, chunked
    like a shell command; the audit row stores it whole too."""
    return ApprovalPresentation(
        "generic",
        ApprovalTitleArgs(),
        "generic",
        _rows(
            _row("Language", clean_label(target.name, 32)),
            *_command_rows("Script", target.command),
            _row("Also governed by", "Send and Delete"),
            _category(category),
        ),
    )


def _goal(
    category: ApprovalCategory, target: ToolTarget, key: ApprovalTitleKey
) -> ApprovalPresentation:
    return ApprovalPresentation(
        key,
        ApprovalTitleArgs(goal=clean_label(target.name, 100)),
        "goal",
        _rows(
            _row("Goal", clean_label(target.name, 100)),
            _row("Action", clean_label(target.action, 32)),
            # Each stored field its own row. A tainted write reaches the
            # card only when every field fits whole, so no ellipsis can
            # appear on a tainted card (task 319).
            *(_row(label, _excerpt(value)) for label, value in target.stored),
            _category(category),
        ),
    )


def _generic(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    return ApprovalPresentation(
        "generic",
        ApprovalTitleArgs(
            site=display_host(target.url),
            app=clean_label(target.app_bundle_id, 160),
            control=clean_label(target.name, 100),
        ),
        "generic",
        _rows(
            _row("Site", display_host(target.url)),
            _row("App", clean_label(target.app_bundle_id, 160)),
            _row("Action", clean_label(target.action, 32)),
            _row("Control", clean_label(target.name, 100)),
            _typed_text(target),
            _category(category),
        ),
    )


def approval_presentation(
    tool: str, category: ApprovalCategory, target: ToolTarget
) -> ApprovalPresentation:
    """The card for one gated tool call, from its resolved target."""
    match tool:
        case "browser_navigate":
            return _browser(category, target, "browser_open_site")
        case "browser_history" | "browser_tabs" if target.action == "navigate":
            # Going back or forward, or opening a tab, opens the address shown.
            return _browser(category, target, "browser_open_site")
        case (
            "browser_look"
            | "browser_find"
            | "browser_screenshot"
            | "browser_links"
            | "browser_viewport"
            | "browser_wait_text"
        ):
            return _browser(category, target, "browser_read_site")
        case "browser_tabs" if target.action == "look":
            return _browser(category, target, "browser_read_site")
        case "browser_upload":
            return _upload(category, target)
        case "browser_act":
            # Acting on a form's fields submits it; any other act uses the
            # resolved control. The detail rows name the action either way.
            key: ApprovalTitleKey = (
                "browser_submit_form"
                if any(clean_label(field, 80) for field in target.fields)
                else "browser_use_control"
            )
            return _browser(category, target, key)
        case "fill_secret":
            return fill_secret_card(category, target)
        case "desktop_look" | "desktop_search" | "desktop_point":
            return _desktop(category, target, look=True)
        case "desktop_act":
            return _desktop(category, target, look=False)
        case "mail_search" | "mail_read" | "mail_draft":
            # The card code lives in its own module (the 400-line limit).
            return mail_presentation(target, tool, _category(category).value)
        case "desktop_clipboard_read" | "desktop_clipboard_write":
            return clipboard_presentation(target, _category(category))
        case "memory_recall" | "memory_write" | "memory_append" | "memory_edit":
            return _memory(category, target)
        case "goal_list" | "schedule_list":
            return _goal(category, target, "goal_read")
        case "goal_create" | "goal_update_progress":
            return _goal(category, target, "goal_update")
        case "shell_run":
            return _shell(category, target)
        case "apple_script":
            return _apple_script(category, target)
        case "schedule_create" | "schedule_delete":
            card = schedule_card(target)
            rows = (*card.rows, _category(category))
            return ApprovalPresentation(card.title_key, card.title_args, "goal", rows)
        case "file_read" | "file_list" | "file_write" | "file_edit" | "file_trash" | "file_undo":
            return file_presentation(_category(category), target)
        case "messages_send":
            return message_presentation(_category(category), target)
        case "messages_read" | "one_time_code":
            return messages_read_presentation(tool, _category(category), target)
        case _:
            return _generic(category, target)


def presentation_from_stored(
    tool: str, category: ApprovalCategory, target: JsonObject
) -> ApprovalPresentation:
    """The card for a stored row: its saved presentation, or one derived
    from the target fields rows stored before presentations existed."""
    stored = presentation_from_json(target.get("presentation"))
    if stored is not None:
        return stored
    fields = target.get("fields")
    text_length = target.get("text_length")
    derived = ToolTarget(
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
    return approval_presentation(tool, category, derived)
