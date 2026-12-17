"""The decode-fixture route and enum table.

One row per route MaxKit calls, derived from the ``perform`` call
sites in the MaxClient sources. The table is explicit on purpose:
``engine/tests/unit/test_decode_fixture_table.py`` extracts the
routes MaxKit calls and every response enum in ``engine/openapi.json``
and fails when either has no row here, so a new route or a new enum
value cannot ship without a fixture that carries it.

``swift_type`` names the type the decode test decodes the fixture as;
it is the type MaxClient's own call returns. ``void`` routes answer
with no body to decode, so their fixture records the status only.
The run-event stream is ``sse``: its fixture is the raw event stream.
An attachment read is ``bytes``: its fixture is the stored file
itself, a picture's PNG (task 623).

Enum slots name a base fixture and the field inside it, in the same
shape the open-response-fields list uses. Every value of every slot
must appear in some fixture: live when the seeded engine produces
it, otherwise in a synthesised variant of the base fixture, marked
synthesised in the manifest. Rare values the seed cannot drive (a
memory recall, a skipped late schedule, a chat timeout) are covered
that way rather than by driving a real run for each one.
"""

from dataclasses import dataclass

from decode_fixture_route import SKILL_ROUTES
from decode_fixture_route import Route as Route


def _route(name: str, method: str, template: str, swift_type: str, kind: str) -> Route:
    return Route(name, method, template, swift_type, kind)


ROUTES: tuple[Route, ...] = (
    _route("health", "GET", "/v1/health", "HealthOut", "json"),
    _route("version", "GET", "/v1/version", "VersionOut", "json"),
    _route("permissions", "GET", "/v1/permissions", "Permissions", "json"),
    _route("permission-request", "POST", "/v1/permissions/request", "Permissions", "json"),
    _route("conversations-create", "POST", "/v1/conversations", "ConversationOut", "json"),
    _route("conversations", "GET", "/v1/conversations", "[ConversationOut]", "json"),
    _route(
        "conversation-rename",
        "PATCH",
        "/v1/conversations/{conversation_id}",
        "ConversationOut",
        "json",
    ),
    _route(
        "conversation-approval-mode",
        "PATCH",
        "/v1/conversations/{conversation_id}",
        "ConversationOut",
        "json",
    ),
    _route("conversation-delete", "DELETE", "/v1/conversations/{conversation_id}", "Void", "void"),
    _route("conversation", "GET", "/v1/conversations/{conversation_id}", "ConversationOut", "json"),
    _route(
        "conversation-change",
        "GET",
        "/v1/conversations/{conversation_id}/change",
        "ConversationChangeOut",
        "json",
    ),
    _route(
        "messages",
        "GET",
        "/v1/conversations/{conversation_id}/messages",
        "[MessageOut]",
        "json",
    ),
    _route(
        "attachment-read",
        "GET",
        "/v1/attachments/{attachment_id}",
        "Data",
        "bytes",
    ),
    _route(
        "message-send",
        "POST",
        "/v1/conversations/{conversation_id}/messages",
        "CreatedRun",
        "json",
    ),
    _route(
        "message-send-queued",
        "PUT",
        "/v1/conversations/{conversation_id}/messages/{message_id}",
        "CreatedRun",
        "json",
    ),
    _route(
        "message-edit",
        "POST",
        "/v1/conversations/{conversation_id}/messages/{message_id}/edit",
        "CreatedRun",
        "json",
    ),
    _route(
        "message-regenerate",
        "POST",
        "/v1/conversations/{conversation_id}/messages/{message_id}/regenerate",
        "CreatedRun",
        "json",
    ),
    *SKILL_ROUTES,
    _route("approvals", "GET", "/v1/approvals", "[Approval]", "json"),
    _route("approval-decision", "POST", "/v1/approvals/{approval_id}/decision", "Approval", "json"),
    _route("goals", "GET", "/v1/goals", "[Goal]", "json"),
    _route("goal-create", "POST", "/v1/goals", "Goal", "json"),
    _route("goal-update", "PATCH", "/v1/goals/{goal_id}", "Goal", "json"),
    _route("goal-delete", "DELETE", "/v1/goals/{goal_id}", "Void", "void"),
    _route("schedules", "GET", "/v1/schedules", "[Schedule]", "json"),
    _route("schedule-create", "POST", "/v1/schedules", "Schedule", "json"),
    _route("schedule-update", "PATCH", "/v1/schedules/{schedule_id}", "Schedule", "json"),
    _route("schedule-approval-mode", "PATCH", "/v1/schedules/{schedule_id}", "Schedule", "json"),
    _route("schedule-delete", "DELETE", "/v1/schedules/{schedule_id}", "Void", "void"),
    _route("scheduler-hold", "GET", "/v1/schedules/hold", "SchedulerHold", "json"),
    _route("scheduler-hold-set", "PUT", "/v1/schedules/hold", "SchedulerHold", "json"),
    _route("schedule-run", "POST", "/v1/schedules/{schedule_id}/run", "ScheduleRunStart", "json"),
    _route("schedule-runs", "GET", "/v1/schedules/{schedule_id}/runs", "[ScheduleRun]", "json"),
    _route(
        "message-send-located",
        "PUT",
        "/v1/conversations/{conversation_id}/located-messages/{message_id}",
        "CreatedRun",
        "json",
    ),
    _route("turn-location", "GET", "/v1/turn-location", "TurnLocationSetting", "json"),
    _route("turn-location-set", "PUT", "/v1/turn-location", "TurnLocationSetting", "json"),
    _route("privacy", "GET", "/v1/privacy", "PrivacySummary", "json"),
    _route("privacy-erase", "POST", "/v1/privacy/erase", "EraseReport", "json"),
    _route("chrome-history", "GET", "/v1/privacy/chrome-history", "ChromeHistoryStatus", "json"),
    _route(
        "chrome-history-delete",
        "DELETE",
        "/v1/privacy/chrome-history",
        "ChromeHistoryStatus",
        "json",
    ),
    _route(
        "chrome-history-consent",
        "PUT",
        "/v1/privacy/chrome-history/consent",
        "ChromeHistoryStatus",
        "json",
    ),
    _route(
        "chrome-history-import",
        "POST",
        "/v1/privacy/chrome-history/import",
        "ChromeHistoryImport",
        "json",
    ),
    # A zip the app saves to a file and never decodes: only its status is recorded.
    _route("privacy-export", "GET", "/v1/privacy/export", "Void", "void"),
    _route("activity", "GET", "/v1/activity", "[ActivityItem]", "json"),
    _route("feed", "GET", "/v1/feed", "[FeedItem]", "json"),
    _route("feed-prompt", "GET", "/v1/feed/prompt", "FeedPrompt", "json"),
    _route("feed-prompt-save", "PUT", "/v1/feed/prompt", "FeedPrompt", "json"),
    _route("feed-generate", "POST", "/v1/feed/generate", "CreatedRun", "json"),
    _route("message-draft", "GET", "/v1/message-drafts/{draft_id}", "MessageDraftOut", "json"),
    _route(
        "message-draft-send",
        "POST",
        "/v1/message-drafts/{draft_id}/send",
        "MessageDraftOut",
        "json",
    ),
    _route("message-draft-edit", "PUT", "/v1/message-drafts/{draft_id}", "MessageDraftOut", "json"),
    _route(
        "message-draft-discard",
        "DELETE",
        "/v1/message-drafts/{draft_id}",
        "MessageDraftOut",
        "json",
    ),
    _route("library", "GET", "/v1/library", "[LibraryItem]", "json"),
    _route("push-preferences", "GET", "/v1/push-preferences", "PushPreferences", "json"),
    _route(
        "push-preference-set",
        "PUT",
        "/v1/push-preferences/{kind}",
        "PushPreferences",
        "json",
    ),
    _route("needs-you", "GET", "/v1/needs-you", "NeedsYouList", "json"),
    _route("ideas", "GET", "/v1/ideas", "[Idea]", "json"),
    _route("ideas-refresh", "POST", "/v1/ideas/refresh", "CreatedRun", "json"),
    _route("idea-dismiss", "POST", "/v1/ideas/{idea_id}/dismiss", "Void", "void"),
    _route("memory", "GET", "/v1/memory/{file}", "MemoryDocument", "json"),
    _route("memory-write", "PUT", "/v1/memory/{file}", "MemoryDocument", "json"),
    _route("memory-changes", "GET", "/v1/memory-changes", "MemoryChangesPage", "json"),
    _route("runs-active", "GET", "/v1/runs/active", "[ActiveRun]", "json"),
    _route("run-stop", "POST", "/v1/runs/{run_id}/stop", "Void", "void"),
    _route("run-resume", "POST", "/v1/runs/{run_id}/resume", "CreatedRun", "json"),
    _route("runs-stop", "POST", "/v1/runs/stop", "StoppedRuns", "json"),
    _route("run-events", "GET", "/v1/runs/{run_id}/events", "RunEvent", "sse"),
    _route("run-steps", "GET", "/v1/runs/{run_id}/steps", "RunSteps", "json"),
    _route("policy", "GET", "/v1/policy", "PermissionPolicy", "json"),
    _route(
        "policy-category",
        "PATCH",
        "/v1/policy/categories/{category_id}",
        "PermissionPolicy",
        "json",
    ),
    _route("policy-challenge", "POST", "/v1/policy/challenges", "PolicyChallenge", "json"),
    _route("policy-never-ask", "PATCH", "/v1/policy/never-ask", "PermissionPolicy", "json"),
    _route(
        "policy-site-rule",
        "DELETE",
        "/v1/policy/site-rules/{scheme}/{host}",
        "PermissionPolicy",
        "json",
    ),
    _route("proof-key", "PUT", "/v1/devices/self/proof-key", "Void", "void"),
    _route("pairing-create", "POST", "/v1/pairing", "PairingCode", "json"),
    _route("pairing-pending", "GET", "/v1/pairing/pending", "[PendingDevice]", "json"),
    _route("pairing-decision", "POST", "/v1/pairing/pending/{device_id}/decision", "Void", "void"),
    _route("devices", "GET", "/v1/devices", "[Device]", "json"),
    _route("device-revoke", "DELETE", "/v1/devices/{device_id}", "Void", "void"),
    _route("device-rename", "PATCH", "/v1/devices/{device_id}", "Void", "void"),
    _route("push-token", "PUT", "/v1/devices/me/push-token", "Void", "void"),
    _route(
        "live-activity-start-token",
        "PUT",
        "/v1/devices/me/live-activity-start-token",
        "Void",
        "void",
    ),
    _route(
        "live-activity-start-token-clear",
        "DELETE",
        "/v1/devices/me/live-activity-start-token",
        "Void",
        "void",
    ),
    _route(
        "live-activity-run-token",
        "PUT",
        "/v1/runs/{run_id}/live-activity-token",
        "Void",
        "void",
    ),
    _route("report", "PUT", "/v1/reports/{id}", "Void", "void"),
    _route("secret-requests", "GET", "/v1/secret-requests", "[SecretRequest]", "json"),
    _route(
        "secret-save",
        "POST",
        "/v1/secret-requests/{request_id}/save",
        "SecretRequest",
        "json",
    ),
    _route(
        "secret-cancel",
        "POST",
        "/v1/secret-requests/{request_id}/cancel",
        "SecretRequest",
        "json",
    ),
    _route("browser-teach", "GET", "/v1/browser-teach", "BrowserTeachState", "json"),
    _route("browser-teach-start", "POST", "/v1/browser-teach/start", "BrowserTeachState", "json"),
    _route("browser-teach-stop", "POST", "/v1/browser-teach/stop", "BrowserTeachState", "json"),
    _route(
        "browser-teach-discard", "POST", "/v1/browser-teach/discard", "BrowserTeachState", "json"
    ),
    _route("browser-teach-save", "POST", "/v1/browser-teach/save", "BrowserTeachState", "json"),
    _route("settings", "GET", "/v1/settings", "EngineSettingsOut", "json"),
    _route(
        "daily-idea-setting",
        "GET",
        "/v1/settings/daily-ideas",
        "DailyIdeaNotificationSettings",
        "json",
    ),
    _route("daily-idea-setting-save", "PUT", "/v1/settings/daily-ideas", "Void", "void"),
    _route("settings-save", "PUT", "/v1/settings", "EngineSettingsSaved", "json"),
    _route("settings-claude", "PUT", "/v1/settings/claude", "Void", "void"),
    _route(
        "settings-claude-choice",
        "GET",
        "/v1/settings/claude-choice",
        "ClaudeChoiceOut",
        "json",
    ),
    _route(
        "settings-claude-choice-save",
        "PUT",
        "/v1/settings/claude-choice",
        "ClaudeChoiceOut",
        "json",
    ),
    _route(
        "settings-instant-commands",
        "GET",
        "/v1/settings/instant-commands",
        "InstantCommands",
        "json",
    ),
    _route(
        "settings-instant-commands-save",
        "PUT",
        "/v1/settings/instant-commands",
        "EngineSettingsSaved",
        "json",
    ),
    _route(
        "provider-models",
        "GET",
        "/v1/providers/{provider_id}/models",
        "[ProviderModel]",
        "json",
    ),
    _route(
        "browser-import-chrome",
        "POST",
        "/v1/browser/import-chrome",
        "ChromeImportResult",
        "json",
    ),
    _route(
        "browser-sign-in-window",
        "POST",
        "/v1/browser/sign-in-window",
        "SignInWindowResult",
        "json",
    ),
    # A card picture's bytes: no JSON body to decode, so the fixture
    # records the status only, as a void route's does (task 626).
    _route("card-picture", "GET", "/v1/media/{media_id}", "Data", "void"),
    # Composer attachments (task 574): the upload's receipt and the
    # delete answer no body the client decodes, so both record the
    # status only. The read is the "attachment-read" bytes row above.
    _route("attachment-upload", "PUT", "/v1/attachments/{attachment_id}", "Void", "void"),
    _route("attachment-delete", "DELETE", "/v1/attachments/{attachment_id}", "Void", "void"),
    # A library thumbnail's JPEG bytes: no JSON body to decode, so
    # the fixture records the status only (task 871).
    _route(
        "attachment-thumbnail",
        "GET",
        "/v1/attachments/{attachment_id}/thumbnail",
        "Data",
        "void",
    ),
)

#: Routes in the schema MaxKit does not call. Each needs its reason;
#: a route MaxKit starts calling must move into ROUTES, and the
#: table test fails until it does.
NOT_CALLED: dict[tuple[str, str], str] = {
    ("GET", "/v1/goals/{goal_id}"): "the goal list carries every goal the app shows",
    ("GET", "/v1/schedules/{schedule_id}"): "the schedule list carries every schedule",
    ("POST", "/v1/ideas/{idea_id}/accept"): "no MaxKit call site accepts an idea yet",
    ("GET", "/v1/pairing/events"): "the pairing stream is not opened through MaxClient",
    ("POST", "/v1/pairing/exchange"): "the pre-auth exchange is not a MaxClient call",
    ("PUT", "/v1/schedules/{schedule_id}/claude"): (
        "no MaxKit call site sets a schedule's model yet"
    ),
    ("GET", "/v1/runs/{run_id}/artifacts/{artifact_id}"): (
        "no MaxKit call site downloads a run artifact yet"
    ),
    ("POST", "/hooks/{schedule_id}"): "signed hooks are called by outside callers, not MaxKit",
    ("POST", "/v1/schedules/{schedule_id}/hook-secret"): (
        "no MaxKit call site rotates a hook secret yet"
    ),
    ("DELETE", "/v1/schedules/{schedule_id}/hook-secret"): (
        "no MaxKit call site removes a hook secret yet"
    ),
    ("GET", "/v1/browser/profiles"): "no MaxKit call site lists browser profiles yet",
    ("POST", "/v1/browser/profiles"): "no MaxKit call site adds a browser profile yet",
    ("PUT", "/v1/browser/profiles/in-use"): (
        "no MaxKit call site switches the browser profile in use yet"
    ),
    ("PUT", "/v1/browser/profiles/{name}/zoom"): (
        "no MaxKit call site sets a browser profile's zoom yet"
    ),
    ("DELETE", "/v1/browser/profiles/{name}"): (
        "no MaxKit call site deletes a browser profile yet"
    ),
}


@dataclass(frozen=True)
class EnumSlot:
    fixture: str
    field: str
    values: tuple[str, ...]


def _slot(fixture: str, field: str, values: tuple[str, ...]) -> EnumSlot:
    return EnumSlot(fixture, field, values)


_CATEGORIES = (
    "web_browsing",
    "desktop_control",
    "memory",
    "payment",
    "send",
    "delete",
    "system_settings",
    "run_commands",
)
_DETAIL_KINDS = (
    "owner_stopped",
    "engine_restarted",
    "schedule_provider_mismatch",
    "desktop_locked",
    "display_asleep",
    "allow_accessibility",
    "allow_screen_recording",
    "quota",
    "timed_out_chat",
    "timed_out_scheduled",
    "timed_out_tidy",
    "timed_out_text_job",
    "timed_out_silent",
)
_ERROR_CODES = (
    "auth",
    "entitlement",
    "quota",
    "reset",
    "transient",
    "malformed",
    "unavailable",
    "interrupted",
    "timed_out",
    "too_late",
    "no_progress",
    "owner_hold_expired",
)
_PROVIDERS = ("claude-subscription", "claude-api", "opencode-go")
_RUN_STATES = ("queued", "running", "done", "error")
_TEXT_KINDS = ("ideas_prompt", "ideas_ready", "memory_tidy_prompt")
_EFFORTS = ("default", "low", "medium", "high")
#: The approval card's title kinds; a refused step carries the same ones.
_TITLE_KEYS = (
    "browser_open_site",
    "browser_read_site",
    "browser_use_control",
    "browser_submit_form",
    "desktop_read_app",
    "desktop_control_app",
    "settings_change",
    "memory_append",
    "memory_edit",
    "goal_read",
    "goal_update",
    "calendar_create_event",
    "calendar_create_reminder",
    "schedule_create",
    "schedule_delete",
    "web_fetch_send",
    "generic",
)

#: A run step's kinds and reasons (task 539), as ``maxd.tool_steps``
#: names them.
_STEP_KINDS = (
    *("page_open", "page_read", "page_act", "page_search", "web_search", "web_fetch"),
    *("app_open", "app_read", "app_act", "calendar_read", "calendar_write"),
    *("reminder_write", "memory_search", "memory_write", "soul_write", "identity_write"),
    *("goal_read", "goal_write", "schedule_read", "schedule_write", "file_read"),
    *("file_write", "file_move", "file_trash", "command_run", "approval_ask"),
    "subagent_start",
    "unknown",
)
_STEP_REASONS = (
    *("owner_denied", "approval_expired", "already_asking", "policy_blocked"),
    *("policy_unreadable", "hard_denied", "unshowable", "owner_control", "run_ended"),
    "cancelled",
    "tool_error",
)

ENUM_SLOTS: tuple[EnumSlot, ...] = (
    _slot("activity", "[].kind", ("chat", "scheduled", "interrupted", "failed")),
    _slot("activity", "[].title_kind", ("prompt", "scheduled", "chat", "restarted", "memory_tidy")),
    _slot("activity", "[].icon", ("chat", "clock", "alert")),
    _slot("activity", "[].state", ("waiting", "running", "finished", "failed", "interrupted")),
    _slot("activity", "[].engine_title_kind", ("ideas", "memory_tidy")),
    _slot("activity", "[].outcome_kind", _TEXT_KINDS),
    _slot(
        "activity",
        "[].actions[]",
        (
            "browsed_web",
            "used_mac",
            "read_goals",
            "updated_goals",
            "read_memory",
            "updated_memory",
            "started_subagent",
            "replied",
        ),
    ),
    _slot("activity", "[].error_detail.kind", _DETAIL_KINDS),
    _slot(
        "activity",
        "[].refusal.reason",
        (
            "blocked_by_policy",
            "policy_unreadable",
            "owner_control",
            "hard_denied",
            "unshowable",
            "unknown",
        ),
    ),
    _slot("activity", "[].refusal.title_key", _TITLE_KEYS),
    _slot("approvals", "[].category", _CATEGORIES),
    _slot("approvals", "[].categories[]", _CATEGORIES),
    _slot("approvals", "[].status", ("pending", "allowed", "denied", "expired")),
    _slot("approvals", "[].details[].kind", ("detail", "command")),
    _slot(
        "approvals",
        "[].icon",
        (
            "browser",
            "desktop",
            "mail",
            "calendar",
            "github",
            "memory",
            "goal",
            "settings",
            "generic",
        ),
    ),
    _slot("approvals", "[].title_key", _TITLE_KEYS),
    _slot("approvals", "[].decided_credential_kind", ("bearer", "device_proof", "never_ask")),
    _slot("conversations", "[].origin", ("chat", "scheduled")),
    _slot("conversations", "[].title_kind", ("literal", "ideas", "memory_tidy")),
    _slot("conversations", "[].preview_kind", _TEXT_KINDS),
    _slot("conversations", "[].approval_mode", ("full_auto", "ask_risky")),
    _slot("messages", "[].attachments[].kind", ("image", "pdf", "text", "video")),
    _slot("messages", "[].run_state", _RUN_STATES),
    _slot("messages", "[].text_kind", _TEXT_KINDS),
    _slot("messages", "[].failure.code", _ERROR_CODES),
    _slot("messages", "[].failure.error_detail.kind", _DETAIL_KINDS),
    _slot("messages", "[].reply_to.author", ("owner", "max", "schedule", "idea")),
    _slot("messages", "[].reply_to.item.type", ("card", "question", "page")),
    _slot("messages", "[].items[].action", ("created", "edited", "appended")),
    _slot("messages", "[].items[].format", ("docx", "xlsx", "pptx")),
    _slot("devices", "[].kind", ("local", "paired")),
    _slot("feed", "[].status", ("done", "failed", "interrupted")),
    _slot("feed", "[].title_kind", ("prompt", "scheduled")),
    _slot("feed", "[].error_detail.kind", _DETAIL_KINDS),
    _slot("feed-generate", ".run_state", _RUN_STATES),
    _slot(
        "message-draft-send",
        ".status",
        ("pending", "sending", "sent", "discarded", "delivery_unknown"),
    ),
    _slot("library", "[].kind", ("file", "media")),
    _slot("library", "[].source", ("you", "max", "web")),
    _slot("push-preferences", ".kinds[].kind", ("approval", "finished", "blocked", "question")),
    _slot("needs-you", ".items[].kind", ("approval", "question", "blocked")),
    _slot("goals", "[].status", ("tracking", "active", "done")),
    _slot("goals", "[].previous_status", ("tracking", "active")),
    _slot("ideas", "[].kind", ("chat", "schedule")),
    _slot("memory", ".file", ("soul", "memory", "identity")),
    _slot("browser-teach", ".phase", ("recording", "review", "unsupported")),
    _slot(
        "browser-teach",
        ".issue",
        (
            "address",
            "sensitive",
            "upload",
            "popup",
            "frame",
            "ambiguous",
            "limit",
            "empty",
            "interrupted",
        ),
    ),
    _slot("browser-teach", ".review[]", ("click", "type", "scroll")),
    _slot("run-steps", ".groups[].steps[].kind", _STEP_KINDS),
    _slot(
        "run-steps",
        ".groups[].steps[].outcome",
        ("ok", "failed", "denied", "timed_out", "stopped", "unknown"),
    ),
    _slot("run-steps", ".groups[].steps[].reason", _STEP_REASONS),
    _slot("permissions", ".accessibility", ("granted", "denied")),
    _slot("permissions", ".screen_recording", ("granted", "denied")),
    _slot("permissions", ".contacts", ("granted", "denied", "not_asked", "limited")),
    _slot("permissions", ".calendar", ("granted", "denied", "not_asked")),
    _slot("permissions", ".reminders", ("granted", "denied", "not_asked")),
    _slot("permissions", ".full_disk_access", ("granted", "denied")),
    _slot("permissions", ".esc_stop", ("ready", "needs_input_monitoring", "unavailable")),
    _slot("permissions", ".automation[].status", ("granted", "denied", "not_asked")),
    _slot("policy", ".categories[].id", _CATEGORIES),
    _slot("policy", ".categories[].choice", ("inherit", "allow", "ask", "block")),
    _slot("policy", ".categories[].effective.ask_risky", ("allow", "ask", "block")),
    _slot("policy", ".categories[].effective.full_auto", ("allow", "ask", "block")),
    _slot("runs-active", "[].status", ("queued", "running")),
    _slot("schedules", "[].kind", ("cron", "once")),
    _slot("schedules", "[].approval_mode", ("full_auto", "ask_risky")),
    _slot("schedules", "[].provider", _PROVIDERS),
    _slot("schedules", "[].blocked.provider", _PROVIDERS),
    _slot("schedules", "[].effort", _EFFORTS),
    _slot("schedules", "[].created_by", ("owner", "agent")),
    _slot("secret-requests", "[].kind", ("password", "api_key", "code")),
    _slot("secret-requests", "[].status", ("pending", "saved", "cancelled", "expired")),
    _slot("secret-requests", "[].decided_credential_kind", ("bearer", "device_proof")),
    _slot("message-send", ".run_state", _RUN_STATES),
    _slot("message-send-located", ".run_state", _RUN_STATES),
    _slot("message-edit", ".run_state", _RUN_STATES),
    _slot("message-regenerate", ".run_state", _RUN_STATES),
    _slot("schedule-run", ".state", ("started", "queued")),
    _slot("schedule-runs", "[].status", ("queued", "running", "done", "error")),
)

#: The run-event stream is not in the schema, so its enum fields are
#: listed from the event decoder: one synthesised event per value.
EVENT_SLOTS: tuple[EnumSlot, ...] = (
    _slot(
        "run-events",
        "type",
        (
            "started",
            "text_delta",
            "tool_call",
            "usage",
            "done",
            "error",
            "approval_requested",
            "approval_resolved",
        ),
    ),
    _slot("run-events", "error.code", _ERROR_CODES),
    _slot("run-events", "error.error_detail.kind", _DETAIL_KINDS),
    _slot("run-events", "approval_requested.category", _CATEGORIES),
    _slot("run-events", "approval_resolved.status", ("allowed", "denied", "expired")),
)

#: One fixture per error code the app formats, and per code-and-detail
#: pair it words specifically. A meaning change with the same shape
#: (a timeout code reused for another kind of run) is invisible to
#: the schema gate; these fixtures pin the words each pair produces.
RUN_ERROR_CODES: tuple[str, ...] = _ERROR_CODES
RUN_ERROR_PAIRS: tuple[tuple[str, str], ...] = (
    ("quota", "quota"),
    ("interrupted", "owner_stopped"),
    ("interrupted", "engine_restarted"),
    ("timed_out", "timed_out_chat"),
    ("timed_out", "timed_out_scheduled"),
    ("timed_out", "timed_out_tidy"),
    ("timed_out", "timed_out_text_job"),
    ("timed_out", "timed_out_silent"),
    ("unavailable", "schedule_provider_mismatch"),
    ("unavailable", "desktop_locked"),
    ("unavailable", "display_asleep"),
    ("unavailable", "allow_accessibility"),
    ("unavailable", "allow_screen_recording"),
)

#: HTTP error codes the app formats by name: the policy refusal
#: reasons and the version refusal. Fixtures carry the status and
#: the engine's error envelope.
POLICY_ERROR_CODES: tuple[str, ...] = (
    "stale_revision",
    "needs_device_proof",
    "needs_device_key",
    "unknown_category",
    "unknown_choice",
    "precondition_required",
    "unknown_site_rule",
)
