"""APNs payloads for the pushes Max sends; pure, so no key or network."""

import json
from collections.abc import Collection, Iterable
from typing import Literal, cast

from maxd.approvals.types import CATEGORIES_KNOWN_TO_SUPPORTED_APPS, ApprovalDetail
from maxd.json_types import JsonObject

#: Apple rejects a payload larger than this many bytes.
MAX_PAYLOAD_BYTES = 4096
BODY_LIMIT = 160
TITLE_LIMIT = 64

#: The category the apps register for the Allow and Deny actions.
APPROVAL_CATEGORY = "APPROVAL"
#: The category the apps register for Deny only, for an approval that
#: covers a category the oldest supported app cannot describe (task
#: 528). An app older than that registration shows no action at all,
#: which is safe: the owner opens the app.
APPROVAL_DENY_ONLY_CATEGORY = "APPROVAL_DENY_ONLY"
#: The category with no Allow, for an approval whose card the owner must
#: open to see what they would allow: the whole stored text a write
#: will keep (task 319 round 2) or a shell command (review-424-r2). An
#: older app that does not know this category shows the push with no
#: action buttons, which is the safe side.
APPROVAL_OPEN_CATEGORY = "APPROVAL_OPEN"
#: The title keys whose notification may offer Allow: the summary
#: names the whole action. Every other key -- memory, goal and
#: schedule writes, a tainted ``web_fetch`` send (its summary names
#: only the host, the query is on the card, task 358), the generic
#: card, and any key this engine does not know -- opens the card
#: instead.
_ALLOW_TITLE_KEYS = frozenset(
    {
        "browser_open_site",
        "browser_read_site",
        "browser_use_control",
        "browser_submit_form",
        "desktop_read_app",
        "desktop_control_app",
        "settings_change",
        "goal_read",
    }
)
#: The categories the apps register so the lock screen hides a finished
#: run's reply and a blocked run's message behind a placeholder.
FINISHED_CATEGORY = "RUN_FINISHED"
BLOCKED_CATEGORY = "RUN_BLOCKED"

#: Localization keys for the fixed titles. The apps look them up in their
#: string catalog, so the engine never ships an English title to the screen.
APPROVAL_TITLE_KEY = "Max is waiting for you"
#: Body keys for the Messages read approvals (task 611): the push names
#: what is read, in the phone's language, instead of the English summary
#: with its raw bundle id (review 528 r2, N4). The code body takes the
#: page's full host as its one argument.
MESSAGES_READ_BODY_KEY = "Max wants to read your Messages."
MESSAGES_CODE_BODY_KEY = "Max wants to read a code from Messages for %@."
#: The secret card's push title; the body names the site, never a value.
SECRET_TITLE_KEY = "Max needs a secret from you"
BLOCKED_TITLE_KEY = "Max is blocked"
#: The fallback title of a finished run with no prompt left, and the body
#: of a finished run with no reply left. Both resolve on the phone.
SCHEDULED_TITLE_KEY = "Scheduled work"
FINISHED_BODY_KEY = "Finished."
#: The fixed titles of the pushes that say a run changed IDENTITY.md or
#: SOUL.md. They never carry the file's text.
IDENTITY_CHANGED_TITLE_KEY = "Max changed its IDENTITY.md"
SOUL_CHANGED_TITLE_KEY = "Max changed its SOUL.md"
#: The bodies of the first-failure push and the final push when a
#: schedule switches itself off after ten failures in a row. Both
#: resolve on the phone, like ``FINISHED_BODY_KEY``.
FAILED_BODY_KEY = "This scheduled run failed."
DISABLED_BODY_KEY = "It failed 10 times in a row, so Max turned this schedule off."
#: The body of a chat the progress watchdog stopped (task 339 review). The
#: run's own reason names the tool it repeated, which stays out of pushes,
#: so the phone words the stop from its catalog instead.
NO_PROGRESS_BODY_KEY = "Stopped: Max kept repeating the same step without getting further."
#: The body of the crash-loop push (task 838). It takes the starts count
#: as its one argument; the app words the notification in its own language.
CRASH_LOOP_BODY_KEY = "Max restarted %@ times in 10 minutes."

#: The custom key every payload carries, so a client decodes without guessing.
KIND_APPROVAL = "approval"
KIND_SECRET_REQUEST = "secret_request"
KIND_OWNER_HELP = "owner_help"
KIND_RUN_FINISHED = "run_finished"
KIND_RUN_BLOCKED = "run_blocked"
KIND_IDENTITY_CHANGED = "identity_changed"
KIND_SOUL_CHANGED = "soul_changed"
KIND_RUN_FAILED = "run_failed"
KIND_DAILY_IDEAS = "daily_ideas"
KIND_SCHEDULE_DISABLED = "schedule_disabled"
KIND_BACKGROUND = "background"
KIND_ENGINE_CRASH_LOOP = "engine_crash_loop"

#: What a background wake-up says changed (task 407). The app refreshes
#: what the event names; the payload carries ids only, never content.
BackgroundEvent = Literal["reply", "approval", "secret_request", "run_ended"]


def cut_on_word(text: str, limit: int) -> str:
    """Collapse whitespace, then cut on a word boundary inside ``limit``.

    A single word longer than the limit has no boundary to cut on and ends
    with the ellipsis at the limit.
    """
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    head = flat[: limit - 1]
    if flat[limit - 1] != " " and " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip() + "…"


def _body(text: str) -> str:
    return cut_on_word(text, BODY_LIMIT)


def _aps(
    alert: JsonObject,
    category: str | None,
    conversation_id: str | None,
    *,
    level: Literal["active", "time-sensitive"] = "active",
) -> JsonObject:
    aps: JsonObject = {"alert": alert, "sound": "default", "interruption-level": level}
    if conversation_id:
        aps["thread-id"] = conversation_id
    if category is not None:
        aps["category"] = category
    return aps


def has_command_row(details: Iterable[ApprovalDetail]) -> bool:
    """Whether a presentation carries a command row.

    A shell command is chunked across ``command``-kind rows; a
    notification cannot show it whole (the body is cut), so such an
    approval gets no Allow or Deny action and a tap opens the full
    card instead (review-424-r2). The row kind is the explicit engine
    field; the English label is never read (review-424-r3).
    """
    return any(detail.kind == "command" for detail in details)


def approval_push_category(
    categories: Collection[str], title_key: str, *, actionable: bool = True
) -> str:
    """The push category for an approval covering ``categories``.

    A card with a Command row (not ``actionable``) opens the card,
    whatever its categories (review-424-r2), and so does a title key
    whose summary does not name the whole action: a memory, goal or
    schedule write, the generic card, or a key this engine does not
    know (task 319 round 2). Otherwise Allow is offered only when every
    covered category is one every supported app knows; anything else
    -- a newer category, or one this engine does not know at all --
    gets Deny only, so the lock screen never offers Allow for an
    approval the app cannot describe (task 528).
    """
    if not actionable or title_key not in _ALLOW_TITLE_KEYS:
        return APPROVAL_OPEN_CATEGORY
    if categories and all(
        category in CATEGORIES_KNOWN_TO_SUPPORTED_APPS for category in categories
    ):
        return APPROVAL_CATEGORY
    return APPROVAL_DENY_ONLY_CATEGORY


def approval_payload(
    approval_id: str,
    summary: str,
    title_key: str,
    run_id: str,
    conversation_id: str | None,
    categories: Collection[str],
    *,
    actionable: bool = True,
    body_loc: tuple[str, tuple[str, ...]] | None = None,
) -> JsonObject:
    """A push for this approval, its actions per ``approval_push_category``.

    It carries the run and its conversation, so the app can open the
    chat the approval belongs to (a scheduled run's home chat, task
    566); the conversation is omitted only when it is not known. The
    title key rides along so the app words the same question the card
    asks.
    """
    body = _body(summary)
    alert: JsonObject = {"title-loc-key": APPROVAL_TITLE_KEY, "body": body}
    if body_loc is not None:
        # A body the phone words from its catalog (en + tr); the summary
        # still rides along for clients that read it.
        alert = {"title-loc-key": APPROVAL_TITLE_KEY, "loc-key": body_loc[0]}
        if body_loc[1]:
            alert["loc-args"] = list(body_loc[1])
    payload: JsonObject = {
        "aps": _aps(
            alert,
            approval_push_category(categories, title_key, actionable=actionable),
            conversation_id,
            level="time-sensitive",
        ),
        "kind": KIND_APPROVAL,
        "approval_id": approval_id,
        "summary": body,
        "title_key": title_key,
        "run_id": run_id,
    }
    if conversation_id is not None:
        payload["conversation_id"] = conversation_id
    return payload


def secret_payload(request_id: str, site: str, conversation_id: str | None = None) -> JsonObject:
    """A push that a secret card waits in the chat, naming the site
    that asked. No value exists yet, and none ever rides a push. The
    conversation id lets a tap open the chat holding the card."""
    body = _body(site)
    alert: JsonObject = {"title-loc-key": SECRET_TITLE_KEY, "body": body}
    payload: JsonObject = {
        "aps": _aps(alert, None, conversation_id),
        "kind": KIND_SECRET_REQUEST,
        "request_id": request_id,
        "site": body,
    }
    if conversation_id is not None:
        payload["conversation_id"] = conversation_id
    return payload


#: The help push's body key, already in both apps' catalogs; the
#: per-kind wording is the client slice's copy (task 249).
HELP_BODY_KEY = "Waiting for you"


def help_payload(request_id: str, kind: str, run_id: str, conversation_id: str) -> JsonObject:
    """A time-sensitive push that the run waits in the live view.

    Reuses the ``APPROVAL_OPEN`` category (no lock-screen action; a tap
    opens Max, and the client opens the live view for this kind). The
    typed kind and ids ride along; no page text ever does.
    """
    alert: JsonObject = {"title-loc-key": APPROVAL_TITLE_KEY, "loc-key": HELP_BODY_KEY}
    return {
        "aps": _aps(alert, APPROVAL_OPEN_CATEGORY, conversation_id, level="time-sensitive"),
        "kind": KIND_OWNER_HELP,
        "request_id": request_id,
        "help_kind": kind,
        "run_id": run_id,
        "conversation_id": conversation_id,
    }


def finished_payload(
    run_id: str, conversation_id: str, title: str | None, summary: str | None
) -> JsonObject:
    """A scheduled run finished; the row opens its chat.

    A missing title means the run had no prompt left, so the phone looks
    the fallback up in its own catalog; a missing summary means the run
    left no reply, so the phone looks ``FINISHED_BODY_KEY`` up the same
    way. A title or summary that is present shows as it arrived.
    """
    if title is None:
        alert: JsonObject = {"title-loc-key": SCHEDULED_TITLE_KEY}
    else:
        alert = {"title": cut_on_word(title, TITLE_LIMIT)}
    if summary is None:
        alert["loc-key"] = FINISHED_BODY_KEY
    else:
        alert["body"] = _body(summary)
    return {
        "aps": _aps(alert, FINISHED_CATEGORY, conversation_id),
        "kind": KIND_RUN_FINISHED,
        "run_id": run_id,
        "conversation_id": conversation_id,
    }


def chat_finished_payload(run_id: str, conversation_id: str, summary: str | None) -> JsonObject:
    """A chat reply finished while no device read it.

    The reply's own first words are the body, so the lock screen keeps the
    text; the RUN_FINISHED category hides them behind the phone's
    placeholder when the owner hides previews. There is no title: the phone
    shows Max's own name, and a chat reply has no prompt excerpt to reuse
    without sending stored English to a Turkish screen. An empty reply
    falls back to the phone's localized "Finished.".
    """
    alert: JsonObject = {"loc-key": FINISHED_BODY_KEY}
    if summary is not None:
        alert = {"body": _body(summary)}
    return {
        "aps": _aps(alert, FINISHED_CATEGORY, conversation_id),
        "kind": KIND_RUN_FINISHED,
        "run_id": run_id,
        "conversation_id": conversation_id,
    }


def chat_failed_payload(
    run_id: str, conversation_id: str, message: str, body_key: str | None = None
) -> JsonObject:
    """A chat reply failed while no device read it; the body says so.

    The body is the run's own diagnostic, as a blocked push carries the
    provider's message, and the category hides it like a finished reply.
    A ``body_key`` replaces it with a fixed body the phone resolves, for a
    failure whose diagnostic is not for the owner's screen.
    """
    alert: JsonObject = {"body": _body(message)}
    if body_key is not None:
        alert = {"loc-key": body_key}
    return {
        "aps": _aps(alert, FINISHED_CATEGORY, conversation_id),
        "kind": KIND_RUN_FINISHED,
        "run_id": run_id,
        "conversation_id": conversation_id,
    }


def blocked_payload(
    run_id: str, conversation_id: str, message: str, resets_at: int | None
) -> JsonObject:
    """The provider's usage window is used up, so the run could not start.

    ``resets_at`` is the epoch second the window resets, when the provider
    said so; the apps format it in the owner's language and time zone
    instead of reading the English timestamp inside ``message``.
    """
    alert: JsonObject = {"title-loc-key": BLOCKED_TITLE_KEY, "body": _body(message)}
    payload: JsonObject = {
        "aps": _aps(alert, BLOCKED_CATEGORY, conversation_id, level="time-sensitive"),
        "kind": KIND_RUN_BLOCKED,
        "run_id": run_id,
        "conversation_id": conversation_id,
    }
    if resets_at is not None:
        payload["resets_at"] = resets_at
    return payload


def standing_changed_payload(
    file: Literal["identity", "soul"], run_id: str, conversation_id: str | None = None
) -> JsonObject:
    """A run changed IDENTITY.md or SOUL.md: a fixed title only, never text."""
    title = IDENTITY_CHANGED_TITLE_KEY if file == "identity" else SOUL_CHANGED_TITLE_KEY
    kind = KIND_IDENTITY_CHANGED if file == "identity" else KIND_SOUL_CHANGED
    alert: JsonObject = {"title-loc-key": title}
    return {"aps": _aps(alert, None, conversation_id), "kind": kind, "run_id": run_id}


def engine_crash_loop_payload(starts: int) -> JsonObject:
    """Task 838: fixed localized count only, no path, log line or owner content."""
    if starts <= 0:
        raise ValueError("the starts count must be positive")
    alert: JsonObject = {"loc-key": CRASH_LOOP_BODY_KEY, "loc-args": [str(starts)]}
    return {
        "aps": _aps(alert, None, None, level="time-sensitive"),
        "kind": KIND_ENGINE_CRASH_LOOP,
        "starts_last_10m": starts,
    }


def daily_ideas_payload() -> JsonObject:
    """A fixed localized title, never any idea text, identifier or count."""
    return {"aps": _aps({"title-loc-key": "Ideas"}, None, None), "kind": KIND_DAILY_IDEAS}


def _failed_payload(
    run_id: str,
    conversation_id: str,
    schedule_id: str | None,
    title: str | None,
    body_key: str,
    kind: str,
) -> JsonObject:
    """A scheduled run failed: the prompt excerpt titles it, as a
    finished run's does, and the body is a key the phone resolves."""
    if title is None:
        alert: JsonObject = {"title-loc-key": SCHEDULED_TITLE_KEY}
    else:
        alert = {"title": cut_on_word(title, TITLE_LIMIT)}
    alert["loc-key"] = body_key
    payload: JsonObject = {
        "aps": _aps(alert, None, conversation_id),
        "kind": kind,
        "run_id": run_id,
        "conversation_id": conversation_id,
    }
    if schedule_id is not None:
        payload["schedule_id"] = schedule_id
    return payload


def failed_payload(
    run_id: str, conversation_id: str, schedule_id: str | None, title: str | None
) -> JsonObject:
    """The first failure after a success; later ones in the streak
    stay silent until the schedule switches itself off."""
    return _failed_payload(
        run_id, conversation_id, schedule_id, title, FAILED_BODY_KEY, KIND_RUN_FAILED
    )


def disabled_payload(
    run_id: str, conversation_id: str, schedule_id: str | None, title: str | None
) -> JsonObject:
    """The final push: ten failures in a row switched the schedule off."""
    return _failed_payload(
        run_id, conversation_id, schedule_id, title, DISABLED_BODY_KEY, KIND_SCHEDULE_DISABLED
    )


def background_payload(
    event: BackgroundEvent,
    *,
    badge: int | None = None,
    conversation_id: str | None = None,
    approval_id: str | None = None,
    request_id: str | None = None,
    run_id: str | None = None,
) -> JsonObject:
    """A silent wake-up (task 407): refresh what ``event`` names.

    No alert, no sound and no text of any kind: the builders take ids
    and the event, so no reply, summary or secret can ride along. The
    badge is the needs-you count at send time when the caller knows
    it; without one the key is absent and the phone keeps its badge,
    which is safer than clearing it with a count nobody computed.
    """
    aps: JsonObject = {"content-available": 1}
    if badge is not None:
        if badge < 0:
            raise ValueError("badge count cannot be negative")
        aps["badge"] = badge
    payload: JsonObject = {"aps": aps, "kind": KIND_BACKGROUND, "event": event}
    for key, value in (
        ("conversation_id", conversation_id),
        ("approval_id", approval_id),
        ("request_id", request_id),
        ("run_id", run_id),
    ):
        if value is not None:
            payload[key] = value
    return payload


def with_badge(payload: JsonObject, badge: int) -> JsonObject:
    """A copy of ``payload`` whose ``aps`` carries ``badge`` as the app icon badge.

    Every push sets it to the needs-you list length read when the push is
    built (task 334), so the icon and the list agree. The builders stay pure:
    only the notifier knows the store. The original payload is not changed.
    """
    aps = cast(JsonObject, payload["aps"])
    return {**payload, "aps": {**aps, "badge": badge}}


def payload_size(payload: JsonObject) -> int:
    """The payload's size in UTF-8 bytes, as Apple counts it."""
    return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def fits(payload: JsonObject) -> bool:
    """True when the payload is inside Apple's size limit."""
    return payload_size(payload) <= MAX_PAYLOAD_BYTES
