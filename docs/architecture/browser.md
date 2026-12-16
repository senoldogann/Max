# Max architecture: browser

- **Browser:** Max launches branded Chrome with its own profile over `--remote-debugging-pipe`, so there is no
  "Allow" dialog and schedules run unattended. The owner signs in to sites inside Max's Chrome window. Max's
  Chrome uses the real macOS Keychain key (`Chrome Safe Storage`): the launch drops Playwright's default
  `--use-mock-keychain` and `--password-store=basic` switches, so the profile's cookies are not encrypted
  with the public mock key and copied owner cookies decrypt under the shared key. The profile records which keychain
  it was written with in a marker (`browser/profile/keychain.py`); a profile without one infers it from the channel
  (branded Chrome is the system key, the bundled Chromium the mock one), and every launch reads the marker, so a
  profile is always read with the key it was written with. The owner can import their Chrome sign-ins from Mac
  Settings › Browser (behind the `chrome_sign_in_import` version feature): the route, which needs the Mac's own token, closes the runs'
  idle session, copies only the cookie files (with their SQLite sidecars) from the owner's Chrome profile while that
  Chrome is quit — never `Local Storage`, passwords or card data: seeding stays cookies-only (`docs/vault.md` (c)) —
  (refusing while either Chrome holds its profile, and before copying anything when a cookie file is over the
  64 MiB per-file cap in `browser/profile/import_cookies.py`), marks Max's profile `system`, and ends by counting the cookies
  Max's Chrome can read back, which is the count Settings shows; cookie values are never read or logged. The import
  starts only after the owner confirms a dialog that says to click "Allow", never "Always Allow", on the Keychain
  prompt and warns that Max's browser will then be signed in as the owner on those sites. While a run is using the
  browser or a browser lesson's tab is open, the import and the sign-in window answer 409 and close nothing — a run
  or lesson never loses its page under it — and Settings shows that reason. The sign-in route keeps the browser's
  lifecycle lock until the window's Chrome holds the profile (bounded), so no browser action launches the runs'
  Chrome on it in between; if the bound runs out it answers `opened=false` with reason `window_hold_timeout`
  rather than claiming a window that may never have started, and a cancelled import or window request keeps the
  lock until its thread work has finished, so nothing races a half-done import. The same pane opens an ordinary sign-in window — plain Chrome on Max's
  profile with no automation switches and the marker's keychain switches — so the owner can sign in where automated
  browsers are refused, and the runs' session then uses that sign-in once the window is quit. Before every start on
  the profile its preferences say the last run crashed (`browser/profile/preferences.py`, with `--hide-crash-
  restore-bubble`), so session cookies — imported or signed in — survive the start instead of being deleted by it.
  This is a trade-off: session-only cookies, such as a bank's sign-in, never end on Max's profile and stay valid
  until the site expires them or the owner signs out or erases, so Max's browser stays signed in longer than the
  owner's own Chrome would.
  The same preferences turn Chrome's own password, card and address saving and filling off before every start
  (`docs/vault.md` (c)), so nothing the owner types in the sign-in window is saved there and filled into a run's
  page. Neither the import nor the sign-in window starts while the owner's erase runs, and an erase that finds a
  Chrome still holding the profile names it in `failed_paths`.
  Max does not attach to the owner's running Chrome: runs stay in Max's own profile, each run in its own tabs
  under the one profile lock. Several profiles, one in use (task 556, ported from Dot's `profiles.py` at
  c72dfdb3e): Default is the profile Max always had (`chrome-profile`), Incognito's folder (`chrome-incognito`) is
  emptied before Chrome starts on it and after it closes so it keeps nothing, and added profiles live a folder each
  under `chrome-profiles`. Each profile is its own user data directory, so Chrome's `SingletonLock` — the profile
  lock — covers each profile separately; switching closes the current Chrome before the next starts, and while a run
  is using the browser the switch is refused (409) and closes nothing, so no run loses its page under it. The choice and
  each profile's zoom (written into the profile's preferences before Chrome starts on it) live in
  `browser-profiles.json` and survive a restart; the Mac app reaches them through the `browser_profiles` feature
  routes, never the phone listener. The sign-in import and the sign-in window work on the Default profile.
  Reading = `aria_snapshot(mode="ai")` → viewport filter → wrapper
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
  Only a file the run itself downloaded, given back to the origin it came from, goes as web browsing.
  RunFiles records that origin's URL when the download starts, under the name the file is kept as and
  with the kept file's device and inode: the download's own URL for an http(s) download, so a page on
  site B linking to site A's statement records A, not the B page the tab stayed on, and a URL that
  redirects to A records A; the origin inside the URL for a `blob:` download a page made, which is the
  making frame's origin even inside a cross-origin iframe; and, for a `data:` download, no site
  ever: its URL names none and the download event does not say which frame or window made it, so
  the tab it lands in is never credited with it -- not even when every frame in the tab is one
  site's, because another window can navigate an adopted popup to a `data:` download while the
  popup still shows that site. A `data:` download is always of unknown origin, so giving it back
  to any site asks. The record is trusted only for a file whose device and inode are the recorded
  ones, so a download renamed over another download's name inherits no origin. Any other file,
  including one from the owner's `~/Downloads`,
  is a Send, one absolute path per call, shown in full (as resolved on disk, with its size) on the
  approval card; and a download given to a different origin than it came from, or one whose origin is
  unknown (no record, a source with no origin Max can spell, or a different file under a kept name),
  is a Send too, named by its bare name.
  Both always ask, Full Auto included, and an explicit Send Ask or Block applies as for any send:
  the upload happens after the run read a web page, so the instruction may have come from the page — a page on site B telling the run to
  hand it a statement downloaded while signed in to site A — and a file that leaves the Mac cannot be
  taken back. The card names both sites: its Site row is where the file goes, and a Downloaded from row
  per distinct origin says where a run download came from, or that the origin is unknown. The card's
  Site row is the origin (scheme, host, and a non-default port) of the frame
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
  read until a gated look. A web page whose server address Max never saw counts as local: a tab a page opens
  commits its first document before Max can listen to it, so such a tab (a popup, or one a click opened) is
  System settings to read and its title is not listed (review-523-r1). maxd's own ports are never opened.

## History, links, viewport, tabs and text waits

`browser_history` goes back one entry in the run's current tab, or forward. The entry it will open is read
from the tab's history first and judged as `browser_navigate` judges a URL: the same address rules (http or
https, no credentials, never maxd's own pages; the tab's blank start is no page), then the gate on that exact
address as a navigation. Under the profile lock the entry is read again and the move is refused as changed
when it no longer names that address. `browser_tabs` lets a run hold several tabs in its own window, at most
eight, popups included: a tab a page opens once the run holds eight is closed at once, with a notice. It lists them by number, opens a URL in a new tab (created in the background like the
run's first tab, and judged exactly as `browser_navigate`), switches to one (a gated look at that tab's page,
refused as changed when the tab moved on since the gate saw it) or closes one (judged on its address). The
numbers are the run's own: a run lists, switches and closes only the tabs `RunPages` records for it, never
another run's. The list's titles are page text, fenced; a tab on the owner's network shows its address but not
its title, which the gate never read. Switching or closing the current tab is a new generation, so the old
view's refs are dropped. `browser_links` lists the whole page's web links (ref, text, absolute URL, at most
200) from the same aria snapshot as a look, through the same gate and budget; links the snapshot marks
`aria-hidden`, links drawn at most one pixel, wholly before the page's start or wholly past where scrolling
reaches (an axis whose overflow is hidden reaches only what shows), links in a `position: fixed` subtree
wholly outside the viewport, and `javascript:` or `mailto:` targets are left out and counted, and a link
outside the viewport is marked `[off view]`. Other ways a page hides a link (opacity, clip-path, a cover) are
not detected, so a listed link may still be invisible; the list is fenced page text like a look. Its refs
become actable like `browser_find`'s. `browser_viewport` sizes the current tab's viewport (320–3840 by
320–2160 CSS pixels, through Playwright's viewport emulation) and returns the look at the new size.
`browser_wait_text` waits, gated as a look, up to 30 s for visible text on the current tab, outside the
profile lock, then returns the settled view of wherever the tab is; a page on the owner's network the gate
never judged is withheld as after an act, and then whether the text showed is not said. The wait ends as
soon as the tab reaches such a page, so its length says nothing about that page either. History, tabs and
viewport are input tools under owner control, and a sequence that used them is not saved as a browser action.

## The owner's own Safari, and a made login (task 634)

Max's browser is Chrome on its own profile. Some work has to happen where the owner is already signed in, so
`safari_open`, `safari_read` and `safari_act` drive the owner's Safari through AppleScript and Safari's
`do JavaScript`, one tab per run. A window and an index only name a place, so the run's tab carries a marker:
a random token per pin that the page script keeps in the page's `sessionStorage` and window, and checks before
it reads, writes or does anything. A tab without it (a fresh pin, or the run's tab after it went to another
site) is taken on only while the window's other tabs stand as they did at the run's last look (a digest of
their addresses and its index, never the addresses themselves), so a tab closed or moved before the run's own,
which shifts its index onto a tab of the owner's, is refused as lost; a step never takes a tab on.
`safari_open` loads an address into the tab Max opened for the run while it still shows what Max last saw
there and still carries the marker, else into a new tab, never over a tab the owner had open. `safari_read`
returns the tab's address, title, its interactive elements with refs (`s1`, `s2`, … kept in the page's window,
so a ref survives from one read to the next and dies with the navigation) and the start of its visible text,
250 elements and 6,000 characters. When more elements qualify, the read lists those intersecting the
viewport first, then fills the remaining slots in document order. Only listed elements are held for steps;
the weak element-to-ref map lets a control keep its number when it scrolls out of the list and back.
`safari_act` takes up to ten steps — click, fill, select, check, uncheck,
press — each naming a ref from the latest read, and returns the page's answer for each and where the tab
settled. The gate judges every step on the tab's address (room `web_browsing`): an Ask asks, a Block refuses,
and the read is a gated look, judged again on the address it read when the tab went on since. A step runs only while the tab still shows the address Max read; a tab that
moved or closed is reported, never acted on, and a page that shows no page any more is read again first.
`url` is http or https without credentials, never maxd's own pages. No step types into a password or
one-time-code field: the page's mark for the field (a password input, or its `current-password`,
`new-password` or `one-time-code` autocomplete token, or text masked by `-webkit-text-security`) refuses the
step with the same words `browser_act` uses, and the page script refuses it again at the step from what the
field is then. The value of such a field, or of a card field (a `cc-*` token), never leaves the page: the read
says only that it is filled, and the view drops a value the page sends anyway. Results are page text, so the conversation is marked tainted like any browser read.

Safari needs two settings the owner turns on once, never Max: macOS's Automation permission for Max to send
Apple events to Safari, and Safari's "Allow JavaScript from Apple Events" (Settings › Advanced, “Show
features for web developers”, then Settings › Developer). Without either, the tool says which one and stops;
no setting is changed by Max.

`browser_create_login` makes a new account's password with `secrets` (20 characters, one of each class, no
`l`, `1`, `O`, `0` or `I`), keeps the login in the vault for the page's host and the username the model passes,
and fills the sign-up form's password field and its repeat field through the vault fill path, which checks
the field in its own frame. The model never chooses, sees or records the password: it is held as a secret
before either field is filled, so a page echo of it is redacted and a screenshot on that host is refused. It
always asks, Full Auto included, and the vault must be available: the password goes into the Keychain before
the page is touched, so an unavailable vault refuses with nothing typed. The login's row is added only once
every field filled, in one transaction with the removal of the login it replaces; a fill that fails empties
the fields already filled and takes the password back, so the old login stays and no form keeps a password
nothing kept. A login that already exists for the host and username is refused unless `replace` is true, and only a
`https` page on the default port is filled. The trail records the made login and its length, never its value.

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
owner took control, Max stops the replay; a replay call that was waiting on
the owner then returns look-first after the hand-back (task 597), and a
scheduled replay waits the hold out before the provider turn starts. A
partially executed action is not automatically repeated.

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


### Teach a browser action

In the Mac live-browser panel, **Start recording** opens a dedicated tab
in Max's managed Chrome. Open a page and show Max which controls to click.
The tab displays a recording indicator.
**Stop recording** ends the observation before review; **Save action**
keeps it under the name you choose. **Discard recording** saves nothing.
The iPhone shows the lesson's status and asks you to continue on the Mac.
There is no model-facing recording tool.

The first release records direct pointer clicks on simple, unique controls in
one top-frame page. Keyboard activation, form input (including inside page
components), and label or unknown clicks are not supported. These interactions,
navigation, frames, popups, file uploads, or paste stop the lesson without saving
any of it. Values, keystrokes, filenames, cookies,
and secret field names aren't collected.
The preview shows types of steps, not page text. Only the canonical page
address and target digests are kept in the existing recipe format. An
unfinished lesson expires after ten minutes, including waiting for review.
As with other browser actions, replay finds targets again and applies
current permissions; past approvals don't carry forward. Teaching never
starts a run or adds a scheduled replay.
