# Max architecture: live view

- **Live view:** one binary WebSocket carries both streams: browser = CDP screencast JPEG frames; desktop =
  ScreenCaptureKit → VideoToolbox H.264. Played with `AVSampleBufferDisplayLayer` on the phone; after returning from
  background the phone flushes and requests a key frame. The Mac app shows the same two streams in its inspector's
  Live panel. Capture runs only while someone watches; one capture is shared, and it follows the newest
  watcher's request (the run its watch names with `run_id`, or the newest run's tab when it names none) at the
  largest size any watcher asked for. A watcher that leaves gives the capture back to what the remaining
  watchers asked for. It shows the idle state while the target run has no tab. While the owner holds a run
  (below), the live view also forwards their pointer, wheel and key input into the held page. The browser
  live preview is capped at 1024 × 640 and 42 fps; larger
  JPEGs slow delivery to target 1.96 Mbit/s of frame data, and a quiet page emits frames only when it changes.
  The browser preview does not resize the browser viewport.
  **Desktop wire:** after the existing device-token message, a connection sends `{"watch":"desktop"}` with
  optional maximum dimensions, `{"request_key_frame":true}` to resynchronize, or `{"stop":true}`.
  The desktop client sends cumulative `{"desktop_ack":sequence}` for the latest frame enqueued to its
  decoder, at least every 100 ms while receiving. At most five desktop frames are in flight. A full window
  drops new frames; after 500 ms without ACK progress the host waits until outstanding frames are acknowledged.
  A `request_key_frame` tells the host the client dropped what it had in flight; the host stops waiting for
  those ACKs and answers with a fresh key frame. A resync sooner than 0.5 s after the previous one does not
  reset the window yet, so a client cannot switch off its back-pressure; it is remembered and applied once
  the 0.5 s floor passes, so the floor delays recovery and cannot cancel it. An ignored resync does not ask
  for a key; one key is forced when the remembered resync applies, at the next frame or ACK, so a client
  asking after every frame gets at most one forced resync key per floor interval. Delivery after a gap
  starts with a forced key frame.
  During an active desktop watch, invalid, backwards or future ACKs close the connection with 1008.
  Once the subscription has closed, late ACKs and resync requests for it neither replace the queued
  end or error nor request a key frame.
  **Owner control:** a connection sends `{"control":"owner","run_id":…}` to take control of one run and
  `{"control":"agent","run_id":…}` to hand it back; the host answers `{"control":holder,"run_id":…}` with who
  holds the run now. The run is the owner's while any connection holds it, and a connection that closes hands
  back every run it held. While the owner holds a run, the run waits (task 597): every tool call of the held
  run blocks in `dispatch_tool`, the one path the MCP and Go routes share, in one slice counted from the
  call's start and kept under the CLI's tool timeout, so the model cannot act on the page, ask the owner or
  end the run meanwhile. A slice that expires while the owner still holds the run returns
  `error [owner_has_control]` telling the model to repeat the call, which waits a fresh slice. The inner
  guards stay instant refusals (before the tool, again after the gate answers, before each step's input, and
  at the `fill_secret` check), so a replay stops cleanly instead of waiting mid-recipe; a refusal that lands
  during a call is held by the same outer wait. After the hand-back a page-changing call that waited (the
  input tools and `browser_action_run`) does not run: it returns `error [view_before_release]` look-first.
  Reads and non-page calls that waited just run, and a waited `browser_look` is itself the fresh look.
  `browser_act`, `browser_upload` (the pending chooser may be one the owner opened) and `desktop_act` on a
  view of that surface taken before the hand-back (even one taken while the owner held control) are likewise
  refused until the run looks again; a `browser_screenshot` counts as a look. A stopped run never looks like
  a hand-back: the board keeps an `ended` state the waiter checks first, and hand-back, a dropped
  connection, the run ending and shutdown all wake waiters. The run's watchdog pauses while the owner holds
  it; a continuous hold past 60 minutes ends the run as `owner_hold_expired`, which the resume button
  recovers. The state is per run and in memory; a run that ends leaves an `ended` tombstone (pruned past a cap) so a waiter
  woken by its end cannot read it as a hand-back. Cross-run scope: while any run
  is held, another run's `browser_extension_load` and `browser_extension_remove` also wait, because an
  extension runs in every tab; `desktop_act` from another run aimed at Max's Chrome is a known limit, not
  fixed here. A background shell job started before the take-over keeps running; only new calls wait. A take-over
  naming a run that is not live is refused: the answer names the agent and nothing is stored, so a finished or
  made-up run id leaves no entry behind.
  Behind the `live_remote_input` feature on `GET /v1/version`, a take-over may carry `"finish_step":true`
  ("finish this step yourself"): the owner finishes the current step in the live view, and handing back lets
  the run continue from the page as they left it, with the stale-view rule above forcing a fresh look before
  the next act. While a connection holds a run it may send `{"input":[…],"run_id":…}` batches of pointer,
  wheel and key events (ported from Dot's `remote_input.py`, c72dfdb3e): each place is a fraction of the
  picture, turned into CSS pixels by the page's layout viewport, and dispatched as CDP
  `Input.dispatchMouseEvent` / `Input.dispatchKeyEvent` / `Input.insertText` on the run's page. Input from a
  connection that does not hold the run is refused with `{"error":…}`; success is silent. Nothing typed is
  stored or logged: a hold keeps counts only (clicks, scrolls, whether anything was typed), named in the
  hand-back log line, and buttons a press left down are let go when the hold ends, by hand-back or by the
  connection closing. The Mac and iPhone live views wire the capture in (`LiveInputCaptureView` over the
  picture, `LiveControlControls` under it): where a run is in context (the chat card and sheet, the Mac
  inspector's Live panel) and the engine lists the feature, "Take control" and "Finish this step yourself"
  (`finish_step`) show; while the engine answers the owner holds that run, Mac pointer, scroll wheel and
  keyboard and iPhone tap, one-finger drag, two-finger scroll and a keyboard field send input batches, and
  "Hand back" returns the run. Input at any other time is dropped in the app, never sent. A refused batch
  (the page cannot take input right now) is worded under the picture and the stream stays live. The
  profile preview names no run, so it shows no controls.
  In the full-screen browser viewer the same controls stay available on both apps.
  While the owner holds the run, the input layer zooms with the picture and the local zoom
  button replaces tap-to-zoom so that a click goes only to the page. Hand-back dismisses
  the iPhone keyboard without sending a deletion to the page.
  In the iPhone viewer, Trackpad is on by default: one finger moves the pointer, a tap clicks
  where it points, and two fingers scroll. Turn Trackpad off to tap the page directly.
  The Mac continues to use its mouse or trackpad as usual.
  A reconnect clears the app's local control state and pending input. The owner takes
  control again on the new connection; seeing the picture return does not restore a hold.
  **Owner help (task 249):** at a login, CAPTCHA or payment step it may not pass, the agent calls
  `request_owner_help` with that typed kind. The run pauses under the owner-holder state (input tools
  refused) and waits; a `help_requested` run event (the kind only, never page text) and a Time Sensitive
  push reusing the `APPROVAL_OPEN` category tell the owner, whose tap opens the chat's help card and live view; the card names the kind, and while help waits the controls offer Take control, then Continue. The owner's
  explicit hand-back (Continue) ends the wait as `help_resolved`/`continued` and the stale-view rule
  forces a fresh look; a disconnect does not resolve it, and Stop, Stop all or shutdown end it as
  `stopped`. Nothing the owner types is stored or logged, as with any hold.
  The browser stream does not use acknowledgements. One viewer selects one stream at a time. Desktop uses the same 32-byte big-endian Max frame header as
  browser: kind 2, frame type 2 for a key or 3 for a delta, with a sequence and Unix-millisecond timestamp.
  A key payload is a big-endian uint16 avcC length, the avcC configuration (SPS/PPS), then one AVCC access unit.
  A delta payload is one AVCC access unit. NAL lengths are four-byte big-endian. After a drop, the viewer
  waits for a new key frame. The first viewer's dimensions set the shared capture, capped at 1280 × 800.
  **Full-screen viewer:** on both apps a tap on a live picture, or the expand control in its corner, shows that
  one stream full screen: pinch zooms, drag pans, a double tap switches between fit and 100%, and the close
  control goes back to the card. The viewer is one more viewer of the same connection rather than a stream of its
  own: `DesktopLiveViewModel` counts its viewers the way `LiveViewModel` already did, so leaving the viewer leaves
  the card's stream running, and closing the card still ends capture on the Mac. The zoom and pan rule is a pure
  function of the gesture and the view's size (`LiveViewerZoom`). 100% cannot show more than the stream holds:
  the host caps the desktop at 1280 × 800 and the browser at 1024 × 640, the client watches at the desktop cap
  already, and a second watch does not enlarge a capture another viewer started. A 5K desktop therefore arrives
  at a quarter of its width, so its text is still soft at full zoom on the phone.
  The desktop path checks the active display, lock state and Screen Recording without prompting; desktop
  errors send a JSON `code` and `error` before closing with 4501. Missing grants use `screen_recording_required`.
  Five seconds with no complete or explicit idle sample ends a frozen capture with `desktop_unavailable`.
  If native stop times out, the adapter detaches its output and invalidates the encoder; it logs the failure
  rather than claiming that macOS completed the stop.
  The encoder targets 36 fps and 1.5 Mbit/s, with no B-frames. On a granted, unlocked test Mac,
  use `uv run python bench/live_desktop.py` from `engine/` to measure fps, bitrate and encode p50/p95
  over the real WebSocket. The native test is opt-in: `MAX_RUN_DESKTOP_LIVE=1 uv run pytest -m mac
  tests/integration/test_desktop_live_mac.py`. Browser JPEG and its messages are unchanged.
  Benchmark
  the stream with `bench/live_browser.py --headless` and compare click latency with
  `bench/browser_act.py --headless --motion` with and without `--live`.
