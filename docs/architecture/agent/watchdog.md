# Max architecture: agent and approvals: progress watchdog

Part of [Max architecture: agent and approvals](../agent.md).

- **Progress watchdog:** every MCP tool result is judged by a pure
  `observe(history, call, result)` over the run's earlier calls. The same call
  failing three times in a row (or succeeding three times with the identical
  result), two calls alternating A-B-A-B with the identical result on each
  side every round, or five tool failures in a row append a nudge to the tool
  result; the pattern continuing appends an ask (stop calling tools and ask
  the owner in the reply), then a stop: later tool calls are refused without
  running and the run ends with a `no_progress` error. Its message is the
  reason, kept in the stored detail and the log; the apps word `no_progress`
  from their own catalog, so the reason's tool names stay out of the chat
  bubble, the Activity row and the push. A changed approach, a success, or a
  changed result while polling clears the pattern, so scrolling and looking
  at each new screen is progress. Results are compared as returned, so a
  result that differs on every call is never identical twice. That holds for
  every result fenced with a per-call nonce (browser and desktop views, also
  after a navigate, a find or an act; `calendar_events` and `reminders_list`;
  `goal_list`, `goal_create`, `schedule_list` and `schedule_create`; a
  `memory_recall` that finds something) and for results that count (the file
  name of a `browser_screenshot`, the revision of a `memory_append`). For
  those calls the watchdog catches a call that keeps failing and a streak of
  failures, while calls that succeed and change nothing end only at the run's
  time limit. A pending result is waiting, not looping, and never counts
  toward a repeat or a cycle: the tool marks it with the typed `pending`
  flag on its `ToolResult`, never by its text. `shell_poll` of a background
  job that still runs and `one_time_code` before the text with the code
  arrives are pending; `browser_wait_text` needs no flag, as its view is
  fenced with a per-call nonce. A finished poll or a found code is not
  pending, so the same answer five times in a row still stops the run. A
  chat stopped as `no_progress` pushes a fixed body the phone words from its
  catalog ("Stopped: Max kept repeating the same step without getting
  further."), never the reason. Separately, a silence watch
  fails a run after 600 seconds with no provider output and no tool working
  (`timed_out`, with a `timed_out_silent` error detail so the apps word it
  apart from a wall-clock timeout); approval waits never count toward it.
