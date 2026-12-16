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
  at each new screen is progress. Browser and desktop views carry a fresh
  nonce on every render; the digest replaces the nonce in the two view
  fences (`web_content`, `untrusted-desktop`) before comparing, so an
  unchanged screen is the identical result again and a scroll-and-look loop
  at the end of a page stops like any other cycle. A call that only reads a
  surface is a pure observation (`browser_look`, `browser_find`,
  `browser_links`, `browser_extract`, `browser_console`, `browser_network`,
  `browser_wait_text`, `desktop_look`, `desktop_search`, and a `browser_act`
  whose steps are all `wait_for`); a call that changes something is an
  action. Observations escalate more slowly when they succeed unchanged,
  because polling is also how a run waits for a slow page: the sixth
  identical observation nudges, the tenth spanning five minutes asks, the
  fourteenth spanning ten minutes stops, and an alternating pair of
  observation calls takes twice those counts over the same spans. Failing
  observations and every action call keep the faster counts above. While the
  owner holds control of the run's live view, browser and desktop calls are
  parked: they neither escalate nor extend a pattern, while other tools
  still count. Results that differ on every call for another reason are
  still never identical twice: the other results fenced with a per-call
  nonce (`calendar_events` and `reminders_list`; `goal_list`, `goal_create`,
  `schedule_list` and `schedule_create`; a `memory_recall` that finds
  something) and results that count (the file name of a
  `browser_screenshot`, the revision of a `memory_append`). For those calls
  the watchdog catches a call that keeps failing and a streak of failures,
  while calls that succeed and change nothing end only at the run's time
  limit. A pending result is waiting, not looping, and never counts toward
  a repeat or a cycle: the tool marks it with the typed `pending` flag on
  its `ToolResult`, never by its text. `shell_poll` of a background job that
  still runs and `one_time_code` before the text with the code arrives are
  pending; a finished poll or a found code is not pending, so the same
  answer five times in a row still stops the run. A chat stopped as
  `no_progress` pushes a fixed body the phone words from its catalog
  ("Stopped: Max kept repeating the same step without getting further."),
  never the reason. Separately, a silence watch
  fails a run after 600 seconds with no provider output and no tool working
  (`timed_out`, with a `timed_out_silent` error detail so the apps word it
  apart from a wall-clock timeout); approval waits never count toward it.
