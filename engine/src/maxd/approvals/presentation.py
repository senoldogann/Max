"""The approval card's title kind, icon and detail rows, per gated tool.

One pure function per gated tool builds the presentation from the resolved
target's real arguments. The title is a closed kind plus typed arguments;
the apps word the question in the owner's language, so no engine-written
sentence becomes the headline. Nothing the model wrote becomes a label:
element names and field names arrive already resolved by the browser or
desktop layer and are cleaned and bounded here, typed text is masked to
its length, and form fields contribute their names only, never their values.
A memory write is the exception: the owner approves the text itself, so its
card shows that text, or a short diff for a rewrite, bounded. The stored
form (JSON out and back) lives in :mod:`maxd.approvals.presentation_wire`
(review-424-r2, the 400-line limit); its two entry points re-export here.
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.presentation_wire import presentation_from_json as presentation_from_json
from maxd.approvals.presentation_wire import presentation_json as presentation_json
from maxd.approvals.summary import clean_label, punycode_host, site_origin, visible_command
from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalDetail,
    ApprovalDetailKind,
    ApprovalIcon,
    ApprovalPresentation,
    ApprovalTitleArgs,
    ApprovalTitleKey,
)
from maxd.json_types import JsonObject
from maxd.memory.diff import LineChange, LineCounts, change_counts

_MAIL_HOSTS = frozenset(
    {"mail.google.com", "outlook.live.com", "outlook.office.com", "outlook.office365.com"}
)
_MAIL_BUNDLES = frozenset({"com.apple.mail", "com.apple.mobilesms"})
_SETTINGS_BUNDLES = frozenset({"com.apple.systempreferences", "com.apple.settings"})
_CATEGORY_LABELS = {
    "web_browsing": "Web browsing",
    "desktop_control": "Mac control",
    "memory": "Memory",
    "payment": "Payment",
    "send": "Send",
    "delete": "Delete",
    "system_settings": "System settings",
}
#: Stored rows are read back cut to 300 characters, so a card row stays under it.
_EXCERPT_LIMIT = 280


def _row(
    label: str, value: str, sensitive: bool = False, kind: ApprovalDetailKind = "detail"
) -> ApprovalDetail | None:
    return ApprovalDetail(label, value, sensitive, kind) if value else None


def _rows(*rows: ApprovalDetail | None) -> tuple[ApprovalDetail, ...]:
    return tuple(row for row in rows if row is not None)


def _typed_text(target: ToolTarget) -> ApprovalDetail | None:
    if target.text is None:
        return None
    return ApprovalDetail("Typed text", f"•••••••• ({len(target.text)} characters)", True)


def _category(category: ApprovalCategory) -> ApprovalDetail:
    return ApprovalDetail("Category", _CATEGORY_LABELS[category])


def _site_icon(host: str) -> ApprovalIcon:
    if host == "github.com" or host.endswith(".github.com"):
        return "github"
    if host in _MAIL_HOSTS:
        return "mail"
    return "browser"


def _browser(
    category: ApprovalCategory, target: ToolTarget, key: ApprovalTitleKey
) -> ApprovalPresentation:
    host = punycode_host(target.url)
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
    host = punycode_host(target.url)
    return ApprovalPresentation(
        "browser_use_control",
        ApprovalTitleArgs(site=host),
        _site_icon(host),
        _rows(
            # The origin, not the bare host: scheme and a non-default port
            # are part of which site receives the file (task 327).
            _row("Site", site_origin(target.url)),
            *(
                _row("Downloaded from", clean_label(source, 300) if source else "unknown site")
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
            _row("Control", "" if app_step else name),
            _row("Key", clean_label(target.key, 40)),
            _typed_text(target),
            _category(category),
        ),
    )


def _excerpt(text: str) -> str:
    """Text for a card row, cleaned and cut to ``_EXCERPT_LIMIT`` with an ellipsis."""
    flat = clean_label(text, _EXCERPT_LIMIT + 1)
    return flat if len(flat) <= _EXCERPT_LIMIT else flat[: _EXCERPT_LIMIT - 1] + "…"


def _joined(lines: tuple[str, ...]) -> str:
    return " / ".join(lines)


def change_fits_card(change: LineChange | LineCounts) -> bool:
    """True when the card shows every added and removed line in full, uncut."""
    if isinstance(change, LineCounts):
        return False
    return all(
        len(clean_label(_joined(lines), _EXCERPT_LIMIT + 1)) <= _EXCERPT_LIMIT
        for lines in (change.added, change.removed)
    )


def _memory_text(target: ToolTarget) -> tuple[ApprovalDetail | None, ...]:
    """What the owner approves: the appended text, or a short diff of a rewrite."""
    change = target.change
    if change is None:
        return (_row("Text", _excerpt(target.text)),) if target.text is not None else ()
    if isinstance(change, LineCounts):
        return (_row("Change", change_counts(change)),)
    return (
        _row("Change", change_counts(change)),
        _row("Adds", _excerpt(_joined(change.added))),
        _row("Removes", _excerpt(_joined(change.removed))),
    )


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
    return ApprovalPresentation(
        key,
        ApprovalTitleArgs(file=file),
        "memory",
        _rows(
            _row("File", file),
            _row("Action", clean_label(target.action, 32)),
            forgotten,
            *_memory_text(target),
            _category(category),
        ),
    )


def _mail(category: ApprovalCategory, target: ToolTarget, tool: str) -> ApprovalPresentation:
    """The card for a Mail call: exactly what the owner is approving.

    A draft's recipients, subject and body, a search's query, or the
    message a read names reach the card whole, with invisible and bidi
    characters made visible (``visible_command``, like the shell card),
    so nothing the owner approves is hidden and no override can
    reorder the rows. The body chunks across rows under the stored-row
    limit; the tool's length cap keeps the chunks bounded.
    """
    bundle = clean_label(target.app_bundle_id, 160)
    action = clean_label(target.action, 32) or "act"
    rows: list[ApprovalDetail] = [
        ApprovalDetail("App", bundle),
        ApprovalDetail("Action", action),
    ]
    if tool == "mail_draft":
        for row in (
            _row("To", ", ".join(visible_command(a) for a in target.mail_to)),
            _row("Cc", ", ".join(visible_command(a) for a in target.mail_cc)),
            _row("Subject", visible_command(target.mail_subject)),
        ):
            if row is not None:
                rows.append(row)
        if target.mail_reply_to:
            rows.append(ApprovalDetail("Reply to", visible_command(target.mail_reply_to)))
            rows.append(ApprovalDetail("Reply all", "yes" if target.mail_reply_all else "no"))
        body = visible_command(target.mail_body)
        chunks = [
            body[index : index + _EXCERPT_LIMIT] for index in range(0, len(body), _EXCERPT_LIMIT)
        ]
        for index, chunk in enumerate(chunks, start=1):
            label = "Body" if len(chunks) == 1 else f"Body {index}/{len(chunks)}"
            rows.append(ApprovalDetail(label, chunk))
    elif tool == "mail_search":
        rows.append(ApprovalDetail("Mailbox", visible_command(target.mail_mailbox)))
        rows.append(ApprovalDetail("Query", visible_command(target.mail_query)))
        rows.append(
            ApprovalDetail("Days", str(target.mail_days) if target.mail_days is not None else "")
        )
    else:
        rows.append(ApprovalDetail("Mailbox", visible_command(target.mail_mailbox)))
        rows.append(ApprovalDetail("Message-ID", visible_command(target.mail_message_id)))
    rows.append(_category(category))
    key: ApprovalTitleKey = (
        "desktop_read_app" if tool in ("mail_search", "mail_read") else "desktop_control_app"
    )
    return ApprovalPresentation(key, ApprovalTitleArgs(app=bundle), "mail", tuple(rows))


def _shell(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    """A shell command's card: the command itself, whole.

    The owner approves the command, so it is shown in full, chunked
    across rows under the stored-row limit; the tool caps its length so
    the chunks always fit. The title stays generic until the apps word
    a shell title (task 320's category brings its own card words).
    """
    # Visibly exact: newlines and tabs are markers, repeated spaces
    # stay, and nothing is cut; the card scrolls (review-424).
    command = visible_command(target.command)
    chunks = [
        command[index : index + _EXCERPT_LIMIT] for index in range(0, len(command), _EXCERPT_LIMIT)
    ]
    rows = [
        _row(
            "Command" if len(chunks) == 1 else f"Command {index + 1}/{len(chunks)}",
            chunk,
            kind="command",
        )
        for index, chunk in enumerate(chunks)
    ]
    return ApprovalPresentation(
        "generic",
        ApprovalTitleArgs(),
        "generic",
        _rows(*rows, _row("Folder", clean_label(target.cwd, _EXCERPT_LIMIT)), _category(category)),
    )


def _goal(category: ApprovalCategory, target: ToolTarget, update: bool) -> ApprovalPresentation:
    return ApprovalPresentation(
        "goal_update" if update else "goal_read",
        ApprovalTitleArgs(goal=clean_label(target.name, 100)),
        "goal",
        _rows(
            _row("Goal", clean_label(target.name, 100)),
            _row("Action", clean_label(target.action, 32)),
            _category(category),
        ),
    )


def _generic(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    return ApprovalPresentation(
        "generic",
        ApprovalTitleArgs(
            site=punycode_host(target.url),
            app=clean_label(target.app_bundle_id, 160),
            control=clean_label(target.name, 100),
        ),
        "generic",
        _rows(
            _row("Site", punycode_host(target.url)),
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
        case "browser_look" | "browser_find" | "browser_screenshot":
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
            # A fill signs in on the top-level host; the card names the
            # control like any other browser act on it.
            return _browser(category, target, "browser_use_control")
        case "desktop_look":
            return _desktop(category, target, look=True)
        case "desktop_act":
            return _desktop(category, target, look=False)
        case "mail_search" | "mail_read" | "mail_draft":
            return _mail(category, target, tool)
        case "memory_recall" | "memory_write" | "memory_append" | "memory_edit":
            return _memory(category, target)
        case "goal_list" | "schedule_list":
            return _goal(category, target, update=False)
        case "goal_create" | "goal_update_progress" | "schedule_create":
            return _goal(category, target, update=True)
        case "shell_run":
            return _shell(category, target)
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
        command=str(target["command"]) if isinstance(target.get("command"), str) else None,
        cwd=str(target["cwd"]) if isinstance(target.get("cwd"), str) else None,
    )
    return approval_presentation(tool, category, derived)
