# Max architecture: browser

- **Browser:** Max launches branded Chrome with its own profile over `--remote-debugging-pipe`, so there is no
  "Allow" dialog and schedules run unattended. The owner signs in to sites inside Max's Chrome window. Max's
  Chrome uses the real macOS Keychain key (`Chrome Safe Storage`): the launch drops Playwright's default
  `--use-mock-keychain` and `--password-store=basic` switches, so the profile's cookies are not encrypted
  with the public mock key and copied owner cookies decrypt under the shared key. A cookie
  import adapter exists (`browser/profile/import_cookies.py`: it copies the owner's Chrome cookie files while
  Chrome is quit), but nothing calls it: no route, CLI or app entry, and onboarding does not offer it. Max
  does not attach to the owner's running Chrome: runs stay in Max's own profile, one tab per run under the
  one profile lock. Reading = `aria_snapshot(mode="ai")` → viewport filter → wrapper
  strip → overlays first → diff → 9,000 character budget, all pure functions. `browser_find` searches the whole page,
  past the viewport and the budget, for matching lines and links (absolute URLs) in the same fence and budget,
  through the same gate as a look; only the refs it shows become actable. `browser_act` runs up to 10 steps and returns
  the settled diff. When a batch clicks, types or selects, the result opens with a step check, fenced as page
  text: the URL, the document title and the focused element (role, name and ref, never its value) before and
  after, and at most eight added and eight removed visible lines. When nothing changed, the check says "no
  change yet" and tells the model to look again before submitting again, because a delayed navigation may start
  after the settle window; the whole check stays within 4096 characters. It is computed from the view before the act
  and the settled view, so it adds no browser round trip. `browser_check` finds a human check (checkbox, Press & Hold, Turnstile, hCaptcha, reCAPTCHA),
  presses it only after the gate approves that exact check, and ends as passed, challenge, unreadable, none or
  unfinished; an unfinished check leaves the tab open (up to ten minutes past the run's end) and returns a cropped image
  for the owner. The document title is labeled separately from visible headings, inside the same untrusted
  view and budget. Two browser tools return an image: `browser_check`'s cropped JPEG of an unfinished
  check, and `browser_screenshot`, a PNG of the run's tab's viewport, or of one element when it is given a
  ref from the latest view, clipped to the viewport (whose size comes from CDP layout metrics, never
  from page JavaScript a page can redefine) and read through the gate like a look and saved as
  `<data_dir>/runs/<run_id>/screenshots/screenshot-<n>.png`. Refusing a screenshot while the page holds a
  password the vault filled is not applied here; task 310 applies it (PR #321), which adds the vault's browser fill. A download a run's tab starts
  (a click, or an address that serves a file) is copied to `<data_dir>/runs/<run_id>/downloads` under a
  safe, unique name, and the next result names it with its size; it is never opened. Chrome's download
  progress cancels one past 200 MB mid-transfer, and nothing of it is kept. Actions and navigations wait
  up to 60 s for the downloads they started. A file chooser is intercepted, so no native dialog opens;
  the run's next result says it opened, and `browser_upload` answers the run's latest chooser on its
  current tab, or, given a file input's ref from the latest view, fills that input with no chooser.
  A page that takes files only through a drop zone takes the same tool with `drop` and the zone's ref:
  the same files, the same plan, the same approval card, whose Action row reads drop and whose Control
  row names the zone. The approved buffers are built into a synthetic `DataTransfer` in the page's main
  world and `dragenter`, `dragover` and `drop` are dispatched on the captured element; CDP
  `Input.dispatchDragEvent` was refused because its file list carries paths the browser opens itself,
  after Max's checks. A capture listener on the target's window records whether a drop with exactly the
  approved names and sizes reached the page, and whether the zone was still in the page then. The result
  says the drop reached the page and tells the agent to look, never that the page uploaded it; no record
  is unconfirmed. The events are composed, so a zone inside a shadow root is recorded too. Page script can
  fake a matching record, so a confirmed drop is never proof the page kept the files. A zone gone before the
  drop reads as a changed target; one removed during it leaves no record and reads as unconfirmed. A page that refuses untrusted events refuses
  this drop, because a dispatched event is untrusted, and `webkitGetAsEntry()` returns nothing for a File
  built in the page, so a widget that reads file-system entries does not take it. A zone with no role and
  no accessible name has no ref in the snapshot, and Max refuses instead of guessing by coordinates.
  Only a file the run itself downloaded goes as web browsing; any other file, including one from the
  owner's `~/Downloads`, is a Send, one absolute path per call, shown in full (as resolved on disk, with
  its size) on the approval card, and it always asks, Full Auto included: the upload happens after the run
  read a web page, so the instruction may have come from the page, and a file that leaves the Mac cannot
  be taken back. The card's Site row is the origin (scheme, host, and a non-default port) of the frame
  holding the input, computed in Python from Playwright's frame URL — through the chooser's element when
  a chooser answers, since a cross-origin iframe's input opens the same chooser and receives the file.
  No page script decides the Site row: a page can overwrite `window.origin` in its own JavaScript world,
  so the origin is never read there. A frame whose URL is not http, https or file (`about:blank`,
  `about:srcdoc`, `data:`, `blob:`, `javascript:`) has no site to show, so the upload is refused before
  the gate; uploads into about:blank iframes are dropped by this limit. A sandboxed http(s) iframe keeps
  its true site on the card, because the document came from that server. On the ref path one element
  handle is held from capture to upload: after the decision and the read, immediately before the upload,
  the upload checks under the same lock that the top page and that handle's frame (by URL) are still the
  ones the decision saw, reads the owner-control/Stop refusal last, and fills the same handle, so no ref
  is resolved after the gate and an iframe that navigated to another origin cannot receive the file under
  the same ref. Several files to an input that takes one and a folder (`webkitdirectory`) input are
  refused before the card (the input check runs at capture on both paths and again in the recheck),
  because Playwright raises those errors before setting anything and they must not read as "the page
  may already have the files". A detached input by ref is refused saying why -- a ref points at what
  the owner can see -- at capture and again in the recheck, where an input re-rendered while the card
  waited is refused the same way. A chooser's input is the page's own element: when it is already out
  of the page at capture (the common shape is an input the page creates, listens on and clicks without
  ever attaching it) it takes the files, and the card and the result name what is known -- the page
  opened the chooser, its input is not in the page, the files went to it. A chooser input that was in
  the page at capture and is out of it at the recheck is not that case and is refused saying why. The
  fill's two steps are bounded separately and the refusal is read again between them; after that last
  check a file can still land within one bounded step (the action timeout, 5 s by default). A take-over
  during that step puts its note on the result. A Stop cancels the call (the file may still land). A
  policy change to Block in that window is not reported. Before the fill, a capture listener for
  `input` is installed on the input itself, recording into an object only Max holds whether the
  event's composed path reached the window; the record is read once, bounded, after a successful fill
  or chooser answer. The record belongs to the fill's own event and no other: the listener keeps
  listening past `input` events the page dispatches itself and records only an event at which the
  input holds exactly the files being given (the expected names and sizes, in order, passed in at
  the install) as file objects other than the ones already on the input at the install, so a page
  that dispatches its own `input` between the install and the fill -- even on the same file
  objects it already holds -- and then replaces the input reads as replaced or
  unconfirmed, never as a success. It means the input was in the page at the moment the files were
  given: a page that takes the files and then removes or replaces the input (the ordinary upload
  widget) is a success, an input already out of the page at that moment is its own result telling
  the agent to look and to upload again only if the page does not show the files, and no record or a
  failed read is the unconfirmed result. The one exception is the chooser input already out of the
  page at capture: its record reads out of the page by construction, and that is a success, because
  the files went to the element the page opened the chooser from; a chooser input in the page at
  capture and out of it when the files are given still reads as replaced. What the record still
  cannot tell: a page that stops the
  fill's `input` event before the record's listener (a capture listener on an ancestor, or an
  earlier capture listener on the input itself), or that clears the files before the record's
  listener runs, leaves no record, so that upload reads as unconfirmed even though the page may have
  the files; an input out of the page reads as its own result even when the page still holds it and
  listens on it, which is why that result says to look first; and a page that sets files with the
  expected names and sizes on the input itself and dispatches `input` -- including copies of files
  the input already holds, since only the same file objects are rejected and swapping one held
  file for a copy of itself passes that check -- or that rewrites the DOM's own functions (the
  listener runs in the page's main world), can still forge the record. A file rewritten in
  place (same inode, same size) after the plan is sent with its new bytes, by design. Hidden files and
  files in hidden folders, anything in Max's data folder other than the run's own downloads, and a path
  the card cannot show exactly as spelled (a double space, a tab, a control character, or run-download
  names that together overflow the card's Files row) are refused before the gate,
  and a symbolic link is judged by its target. Every file, including a run download, must have exactly
  one hard link during planning and on the open file descriptor before any bytes are read. Each check
  only sees the link count at that instant; it does not prove where the file came from or that its
  contents stayed the same. The files are resolved again after the gate decides, then read into memory
  once, as buffers the browser gets instead of paths, under a 48 MiB cap on the call's total (Playwright
  refuses buffers totalling 50 MiB), summed from the planned sizes before the gate and kept
  as a running total while reading. No file I/O of an upload path runs on the event loop: resolving,
  stating, re-spelling and reading run on one dedicated single-worker thread under a named timeout (5 s
  for the checks, 30 s for the read), because a macOS privacy dialog can block the syscall; a timeout
  refuses, saying macOS may be waiting for the owner to allow access, and at most that one thread can be
  stuck. Path checks compare paths folded for case and Unicode normalisation and the path as the disk
  spells it, because the owner's disk is case-insensitive and stores names decomposed. Chat attachments do not exist in the
  engine yet. The tools and live view share one session and profile, but every run
  owns its own tab: it opens on the run's first browser action, behind the tab in front (created over CDP
  with `background`, so a run starting does not take the owner's tab or bring Chrome forward), every tool acts only on that
  tab and its own view and refs, and it closes when the run ends. When no Chrome window exists, creating the
  tab opens one. There are no tab groups; tabs are tracked per run, and an open that times out closes the
  target it created, so no tab is left behind unrecorded. When a run's page closes, crashes, or
  disconnects, its dead handles are discarded and its next action opens a fresh tab. Page refs from the old page
  are invalid; an interrupted action is not replayed. Each run's browser tools take that run's own lock, so a run
  waiting on a long `browser_check` never holds another run's tools; launching and closing the browser stay on
  one profile lock. A tab the run's own `browser_act` opens (`target=_blank`, `window.open`) becomes the run's tab, and the tab that opened it stays until the run ends, so the run falls
  back to it when the new tab closes; a tab a page opens by itself stays in the background and closes with the
  run. Dialogs are answered at once: dismissed, except that a `confirm()` raised by a step the gate passed as a
  commit (pay, send, delete, settings) is accepted. Each new tab and dialog is a notice, fenced as page text, at
  the top of the run's next view. No page gets clipboard access: long text is inserted as one input event.
  Opening or reading a page on the owner's own network (by its address, in every spelling Chrome accepts, or by
  the address it was served from) is System settings in the gate; a click or redirect that lands there is not
  read until a gated look. maxd's own ports are never opened.

## Max's pointer in the page

While a run drives a tab, the page shows Max's own pointer: a Max-blue arrow with a white edge, a soft halo,
a label naming the step ("Max · click") and a ring on each click, plus a small "Max bu sekmede çalışıyor"
badge in the top right corner. It is drawn inside the page, so it shows the same in Max's Chrome, in the owner's
own Chrome session and in the live view stream. One overlay element per tab is put in through CDP, by
`Page.addScriptToEvaluateOnNewDocument` for every document a navigation opens and by an evaluate for the
current one; its markup lives in a closed shadow root and its state in the named CDP isolated world
`max-agent-cursor`, so the page's own scripts cannot read or style it. The host is a random custom element
name per session with `pointer-events: none`, `aria-hidden` and the top z-index, so it never takes a click,
never appears in the accessibility snapshot and never shifts layout. Every `browser_act` step that has a point
(click, type, select, scroll, click_at, drag_at) moves the pointer there before it acts and rings on a click; an
upload moves it to the input before the files go in. A navigation keeps the pointer where it last was. The
overlay is taken out before any picture the model gets (`browser_screenshot`, the masked screenshot and the
human check's crop), at run end, on Stop, on Stop all and when the owner takes control, and a tab the run
hands to the owner keeps no badge. `prefers-reduced-motion` turns the sway, the halo and the ring off. A
cursor call is bounded (250 ms) and never fails an action: the pointer is decoration, so a page that does not
answer it still gets the step.

## Saved browser actions

When the owner asks Max to save a routine, `browser_action_save` can name the
chat's latest supported, successful browser sequence. Saving does not execute
it or give it any new permission. Recipes are local to Max, kept under
`<data_dir>/browser-actions`, and an existing name is not replaced silently.
The recent trail is kept in memory only. Saved steps carry a fingerprint of a
target's role, accessible name and ancestors, not a Playwright ref, arbitrary
selector, screenshot, page content, or typed value. For ordinary text fields,
replay takes explicitly supplied inputs by name. Credentials, human checks,
payment fields, account creation and uploads are not recorded or replayed.
A failed, unsupported or disrupted action can make the sequence ineligible.

`browser_action_run` starts from the saved plain HTTP(S) address, checks the exact
origin and path, and re-resolves a single, unambiguous control before each
step. It uses the same browser tools and current approval gate as a model
step, including owner take-over, Stop and current permission policy. Prior
approval is never reused. If the page changed, a step was refused, or the
owner took control, Max stops and shows the latest page state it was permitted
to read. A partially executed action is not automatically repeated.

An unchanged recurring schedule can use a recipe only after two distinct
successful firings produced the same supported sequence. Only a form value
found once verbatim in the schedule prompt can become a scheduled input; the
record stores offsets, not the value. The recipe is tried before the next
provider turn. The provider learns whether it completed or stopped so it can
check the outcome without repeating completed steps. The recording is set
aside before the attempt; an interrupted or unsuccessful replay has to be
learned again. It never edits the schedule itself. An Ask for a replayed step
waits for the owner as it would during a regular scheduled run. A firing that
waited in its home chat keeps its original slot binding. A queued firing
recovered after a restart has no in-memory binding and runs normally without
a pre-model replay.
