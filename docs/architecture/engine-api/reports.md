# Max architecture: engine and API: problem reports

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **Problem reports (API 2):** Local and paired devices may submit `PUT /v1/reports/{id}`.
  There is no HTTP read or delete endpoint. Authenticate and check new-report budget before reading the bounded
  request stream (6 MiB). Each report includes a UUID v4 `id` matching the path, UTC `created_at`, a 1–4000
  character `note`, `platform` (`ios` or `macos`), `app_version`, `app_build`, `os_version` and
  `device_model` (1–64 characters each), integer `api_version` (at least 1), a `connection` state (`live`, `lost`,
  `stale_token`, `unavailable`, `offline`, `needs_update`), `screen` (a short lowercase identifier),
  nullable `conversation_id` (up to 64 characters when present), `events`, `previous_session_events` and nullable base64 `screenshot_jpeg`.
  Each event list holds at most 200 items; together they serialize to at most 64 KiB. Every event has a UTC
  `at` and a `kind`: `http` (standard method, route ≤200, status, ms, optional error_code ≤64 and request_id UUID v4),
  `stream` (event:
  connect/disconnect/reconnect/decode_failure, detail ≤200 characters), `connection` (from, to, reason
  ≤200), `decode` (type ≤100, coding_path ≤300), `screen` (screen), `poll` (route ≤200, status, count), or
  `timing` (`name` `chat_open`, nonnegative `ms` and `message_count`). The optional `app_metrics` list holds at
  most 7 typed MetricKit summaries, newest first (`kind` `metric` with UTC period and optional nonnegative duration, CPU,
  memory and exception counts; or `kind` `diagnostic` with UTC `at`, a closed diagnostic kind and optional
  ≤200-character `exception_type`, `exception_code`, `signal` and `termination_reason`). No call stacks or file
  paths are carried. Both additions are advertised by the `report_metrics` feature; an engine before it refuses
  them, and the apps send neither until the feature is listed.
  Store assigns `device_id`, `engine_version`, `received_at`, canonical `body_sha256`, `status`
  (open/closed), `closed_by` (up to 512 characters), `closed_at` and `has_screenshot`. A new submission
  returns 201 and its ID. An identical retry (even from another authorized device) returns 200 with
  the ID; missing optional fields and explicit nulls hash alike. A body without `app_metrics` omits
  that key from the hash, matching rows stored before `report_metrics`; a row stored before this fix
  with `"app_metrics":null` in its hash is still accepted on replay when the body has no metrics.
  Different content or changed metrics under the same ID returns an empty 409. Invalid input
  returns a fixed 422.
  Only new reports count against 30 per device per hour. At most 200 reports may be open and screenshot
  storage is capped at 500 MiB; 507 includes the current counts. The screenshot only accepts JPEG
  signature bytes and at most 4 MiB; no image decoder runs. Files are in `reports/` (0700) as private
  0600 JPEGs, excluded from Time Machine on macOS. A committed report whose screenshot is missing
  can repair it on identical replay; a closed report's deleted screenshot is never restored by replay.
  The local `maxd-reports list [--status open|closed]`, `show <id>`, `close <id> --by <text>`,
  `reopen <id>` and `delete <id>` work with an existing `MAX_DATA_DIR` even while maxd is stopped.
  The CLI never creates or migrates a database. Closing commits the report update before deleting the
  screenshot. The API logs metadata counts only, never the note, events or JPEG;
  a valid optional `X-Max-Request-Id` becomes `request_id` on an existing access-log line without enabling
  logs for successful polls. An older API 2 daemon without intake returns 404; the apps retry later.
