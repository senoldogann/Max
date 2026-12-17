# Max architecture: engine and API: diagnostics

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **Diagnostics:** the engine writes typed lines to `diagnostics.jsonl` in its log folder (0600, rotated at
  8 MiB, three older files kept), never to `maxd.log`: a support bundle may carry these lines, so every field is
  a closed token, a number or an engine id, and no field is free text. Each line carries `at` (UTC) and `kind`,
  then its kind's fields. `run_admitted` (`request_id`, `run_id`, `outcome` created/replayed/queued) is written
  where a message is admitted, once per request. `request_answered` (`request_id`, `method`, `route` template,
  `status`, `duration_ms`, `code`) answers one request. `provider_call` (`run_id`, `provider`, `model`,
  `duration_ms`, `status`, `code`) is one provider stream, with no HTTP status or selected model (`custom`).
  `tokens_in` is measured fresh input, `tokens_out` is the reported run output, and `cache_read`,
  `cache_creation` and `num_turns` belong to the run, never a child-only or parent-only estimate.
  Unavailable metrics stay null, including `ttft_ms` and the last measured `model_gap_ms`.
  Existing run events still carry aggregate input/output; the additional usage keys are optional.
  `tool_step` (`run_id`, `tool`, `outcome` ok/error, `duration_ms`, `code`) is one tool call, a name
  outside the registry written as `external`. `ttft_ms` and `model_gap_ms` are that call's provider clocks, if known.
  `gate_decision` (`run_id`, `request_id`, `tool`, `decision` allowed/asked/refused, `category`, `resolution`
  allowed/denied/expired, `reason` owner/block/expired/policy_unreadable/ended/hard_deny/already_asking) is one approval check;
  `request_id` is the device request that decided a card, recorded only once a decision exists, and a check
  cancelled after the owner answered still writes that answer as its `resolution`, with reason `ended`.
  `run_finalized` (`run_id`, `status` finished/failed/cancelled/timed_out, `duration_ms`, `code`) is a run's one
  end line, written where its terminal event commits and before the notify that follows, so every end state
  leaves exactly one; its duration runs from the row's `created_at` to the terminal write. A row time that is
  not text, does not parse, or is after the end gives no duration anyone measured, so that run gets no end line:
  the failure is logged as `run_end_line_unbuilt` and counted. A failed sink write never fails a run; failed
  writes and unbuilt lines are counted apart (`failed_writes`, `unbuilt_lines`, their sum `failures`) so a
  manifest reader can tell a broken file from a line that was never built.
  The same rollup writes a daily file, `daily-rollup.jsonl` (0600), with one row per UTC day:
  `day`, `responses_5xx` and `restarts` only; it keeps no request id, method, route, status,
  code or duration. A 5xx is one `request_answered` line with status 500-599. Each maxd start
  after taking the data-directory lock counts one restart, including a first start or a start
  that then fails. Daily rows keep exactly 30 UTC days, today included, with failure state
  separate from the minute rollup; rewrites coalesce per drained queue and re-read under a sidecar
  lock, so shared-log-dir writers keep both increments. An abrupt exit can lose a queued restart.
