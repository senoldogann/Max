# Browser parity with Dot

Task 552. A read-only comparison of the browser work Dot had, at commit
`c72dfdb3e` (`src/dotagent/browser/`, `src/dotagent/tools/browser*.py`,
`src/dotagent/tools/page_files.py`), with Max at `0b483487`.

Method: each capability was read in the Dot source at that commit, then
searched for in Max under `engine/src/maxd/browser/`,
`engine/src/maxd/agent/tools/browser*.py`, `engine/src/maxd/live/`, the API
routes and `docs/architecture/browser.md`. A row is `present` only when the
code that does the work is on `origin/main`; a design note alone is not a
capability. Where a Max counterpart is missing, the search is named in the
Note column.

## Gap table

### Profiles and sessions

| Capability | Dot file | Max | Max file(s) | Note |
| --- | --- | --- | --- | --- |
| Dedicated Chrome profile driven by Playwright | `session.py` | present | `browser/driver/launch.py`, `browser/profile/layout.py` | Max starts branded Chrome on its own profile directory. |
| Launch over `--remote-debugging-pipe`, so no Allow dialog | `driver.py` | present | `browser/driver/launch.py` | Stated in `docs/architecture/browser.md`. |
| Attach to the owner's already open Chrome over `DevToolsActivePort` (Chrome 144+) | `attach.py` | absent | searched `DevToolsActivePort`, `remote-debugging-port` | Max never attaches; `browser.md` says so. |
| Switch a running session between own Chrome and the owner's Chrome | `modes.py` | absent | searched `mode`, `attach` in `browser/` | No mode setting exists. |
| Two sessions, one per mode, made on first use | `pool.py` | absent | `browser/service.py` | One browser service, one session. |
| Several profiles, one in use, an Incognito one, per-profile zoom | `profiles.py` | present | `browser/profiles.py` | Task 556; the choice and zoom persist in `browser-profiles.json`. |
| Profile lock so two holders never share the user data directory | `profile_lock.py` | present | `browser/driver/launch.py`, `shutdown.py` | One profile lock; stated in `browser.md`. |
| Copy a personal Chrome's cookies and local storage into Max's profile | `chrome_import.py` | partly | `browser/profile/import_cookies.py` | Max copies cookies only, never local storage (`docs/vault.md` (c)). |
| Keychain marker: mock or system key, so a profile is read with the key it was written with | `keychain.py` | partly | `browser/driver/launch.py` | Max always uses the system key; there is no marker file. |
| Cookie count check that ends an import (`dotx browser import-chrome`) | `readable.py` | absent | searched `readable`, `import-chrome` | No command line for an import. |
| Open an ordinary, non-automated Chrome window for the owner to sign in | `login.py` | absent | searched `login`, `not automated` | Sign-in happens in the run's automated tab. |
| Tab ledger, so a crashed process's tabs are closed by the next one | `ledger.py` | absent | `browser/driver/pages.py` | Tabs are tracked per run in memory only. |
| One tab per run, created in the background, adoption of a tab the run opens, close on run end | `session.py`, `pages.py` | present | `browser/driver/pages.py`, `launch.py` | Stated in `browser.md`. |
| Channel choice (Chrome, beta, canary) | `channels.py` | absent | searched `beta`, `canary` | One bundled binary. |
| Keep the front application when a page opens a tab | `window.py` | absent | `browser/driver/launch.py` | Max opens its tabs in the background instead; no control. |
| Playwright frame-detach workaround | `upstream.py` | absent | searched `_on_frame_detached` | No monkey patch; the upstream bug is unhandled. |

### Navigation and reading

| Capability | Dot file | Max | Max file(s) | Note |
| --- | --- | --- | --- | --- |
| Page as a pruned AI aria snapshot with a viewport filter and a budget | `snapshot.py` | present | `browser/snapshot/` | Same model; `browser_look`. |
| Find in the whole page, past viewport and budget | `snapshot.py` | present | `agent/tools/browser.py` | `browser_find`, same gate and fence as a look. |
| Step check after a batch: URL, title, focused element, added and removed lines | `render.py` | present | `browser/driver/check*.py` | Computed from the two views, no extra round trip. |
| Dialogs answered at once, a commit `confirm()` accepted | `pages.py` | present | `browser/driver/page_events.py` | Stated in `browser.md`. |
| Downloads copied to the run's folder under a safe name, 200 MB cap | `pages.py` | present | `browser/driver/pages.py` | Stated in `browser.md`. |
| Screenshot of the viewport or one element, clipped to it | `look.py` | present | `agent/tools/browser_files.py` | `browser_screenshot`; size from CDP layout metrics. |
| Ref marks drawn on the model's screenshot | `labels.py` | absent | searched `MARK_CAP`, `labels` | The model gets refs in text only. |
| Console messages and uncaught script errors read per tab | `console.py` | absent | searched `console_message`, `console` | No listener. |
| XHR and fetch JSON a page used, read in one call | `network.py` | absent | searched `request`, `response` in `browser/` | Only the rendered page is read. |
| Records read by a CSS field spec, secrets never read | `extract.py` | absent | searched `selector`, `extract` | `browser_find` finds lines, not records. |
| Page text always inside a nonce fence, trusted header first | `render.py` | present | `browser/view/render.py` | Same rule. |
| A local page shown whole, with the files it names written in | `tools/page_files.py` | absent | `agent/tools/present.py` | `present_items` renders cards and files, not a page with its assets. |

### Forms and sign-in

| Capability | Dot file | Max | Max file(s) | Note |
| --- | --- | --- | --- | --- |
| A batch of up to 10 steps, classified once from its targets | `driver.py` | present | `agent/tools/browser.py`, `agent/gate/` | `browser_act`. |
| Never type into a password, one-time-code or card field | `safety.py` | present | `browser/driver/secret_fields.py` | Checked in the field's own frame just before typing. |
| Fill a saved password from the vault | `safety.py` | absent | `browser_files.py` keeps a `TODO(task 310)` | Vault store and helper exist; no `fill_secret` in the browser. |
| Refuse a screenshot while the page holds a vault password | `safety.py` | absent | `agent/tools/browser_files.py` | Same `TODO(task 310)`. |
| Sign in with a saved password in an ordinary window | `login.py` | absent | searched `login` | Depends on the ordinary window row above. |
| Record the owner's own steps to teach a task | `teach.py` | absent | searched `TEACH_SCRIPT`, `teach` | Nothing records owner steps in the page. |
| Save a chat's browser batches as a site action and replay it through the gate | `site_actions.py`, `tools/browser_actions.py` | absent | searched `site_action` | No store and no `browser_action_save`. |
| Replay a schedule's recorded batches before the model's first step | `job_replay.py`, `job_replay_store.py` | absent | searched `job_replay` | Schedules have no browser recording. |

### Uploads and attachments

| Capability | Dot file | Max | Max file(s) | Note |
| --- | --- | --- | --- | --- |
| File chooser intercepted, so no native dialog opens | `pages.py` | present | `browser/driver/files.py` | Stated in `browser.md`. |
| `browser_upload` answers the chooser or fills a ref'd input | `session.py` | present | `agent/tools/browser_files.py` | Both paths. |
| Upload is a Send in the gate, always asks, Site row from the frame URL | `safety.py` | present | `agent/tools/browser_files.py`, `upload_plan.py` | Computed in Python, never from page script. |
| Hidden files, links, hard link count and 48 MiB total rules | `safety.py` | present | `agent/tools/upload_plan.py`, `upload_read.py` | Stricter than Dot. |
| One-shot `input` record that shows the files reached the page | — | present | `agent/tools/upload_read.py` | Max only; not in the Dot files read. |
| Attach a file from the chat composer to a social composer | `attach.py` | absent | `docs/composer-attachments.md` is a design | `browser.md`: chat attachments do not exist in the engine yet. |

### Human checks and consent

| Capability | Dot file | Max | Max file(s) | Note |
| --- | --- | --- | --- | --- |
| Find a human check in the page or any frame (hCaptcha, reCAPTCHA, Turnstile, own button) | `human_check.py` | present | `browser/driver/check_scan.py`, `check_probe.py` | `browser_check`. |
| Press a checkbox or one-tap check and poll until it clears | `human_check.py` | present | `browser/driver/check.py`, `check_logic.py` | Ended as passed, challenge, unreadable, none or unfinished. |
| Press & Hold check | `human_check.py` | present | `browser/driver/check_logic.py` | A held pointer, not a click. |
| Image grid or drag puzzle returned as a picture for the owner, tab left open | `human_check.py` | present | `browser/driver/check_end.py` | Cropped JPEG, tab open up to ten minutes. |
| The gate approves that exact check before the press | `safety.py` | present | `agent/gate/`, `browser/driver/check.py` | Stated in `browser.md`. |
| Cookie banner recognised as an overlay and shown first | `snapshot.py` | present | `browser/snapshot/viewport.py` | `cookie`, `consent`, `gdpr`, `çerez`. |
| A rule that answers a consent banner without the model | — | absent | searched `consent` | The model clicks it; the gate classifies the click. |

### Scripts and safety

| Capability | Dot file | Max | Max file(s) | Note |
| --- | --- | --- | --- | --- |
| URL rules before anything is opened: private networks, loopback, own ports | `safety.py` | present | `browser/driver/launch.py`, `agent/gate/` | Owner-network pages are System settings in the gate. |
| Payment guard script that catches a page script's own `el.click()` | `payment_guard.py` | absent | searched `PAYMENT_GUARD`, `browser_eval` | Max has no `browser_eval`; clicks are judged by name in the gate. |
| Unpacked Chrome extension loaded over CDP, with an install and persistence approval | `extensions.py`, `tools/browser_extensions.py` | absent | searched `LoadUnpacked`, `extension` | `browser/profile/layout.py` only says extensions stay behind on an import. |
| A DevTools debug port for a run's own scripts | `devtools.py` | absent | searched `debug_port` | The pipe is the only channel. |

### Owner control and diagnostics

| Capability | Dot file | Max | Max file(s) | Note |
| --- | --- | --- | --- | --- |
| Live view of the run's page, following the watched run, with a watchdog | `session.py` | present | `live/browser*.py` | CDP screencast, task 138. |
| Owner holds and hands back a run, and the run's tools wait meanwhile | `session.py` | present | `live/handoff.py`, `agent/tools/dispatch.py` | Pure `RunControl` rules; the wait is the outer dispatch loop (task 597). |
| Owner pointer, wheel and key events into the held page | `remote_input.py` | absent | searched `Input.dispatch`, `dispatch_mouse` | The owner can hold control but cannot click or type through the view. |
| Hand the run's page to the owner to finish a step | `session.py` | absent | `live/handoff.py` | Control moves, input does not. |

## Missing capabilities to port

Each line is one board task. Acceptance criterion in one sentence.

- **Attach to the owner's open Chrome** (`attach.py`): Max works in a tab of
  the owner's own Chrome over `DevToolsActivePort`, and never in their other
  tabs.
- **Switch a running session's mode without a restart** (`modes.py`,
  `pool.py`): the setting survives a restart and the idle session is made on
  first use.
- **Chrome profile import, wired and checked** (`chrome_import.py`,
  `readable.py`): one command imports cookies (never local storage,
  `docs/vault.md` (c)) with Chrome quit, and ends by counting the cookies it
  can read.
- **Ordinary window for signing in** (`login.py`): the owner signs in to a
  site in a window that does not report being automated, and the run's
  session uses that sign-in.
- **Several profiles, one in use, and Incognito** (`profiles.py`): a profile
  choice that empties the Incognito folder before and after each start.
- **Console and network readers** (`console.py`, `network.py`): one call
  returns the tab's console errors or the JSON behind a list, read only.
- **Record extraction by CSS spec** (`extract.py`): a spec of fields returns
  records, and a field that takes a secret is never read.
- **Site actions: save, list, replay** (`site_actions.py`,
  `tools/browser_actions.py`): a chat's batches are saved as a versioned
  action and replayed with every step still judged by the gate.
- **Schedule job replay** (`job_replay.py`): a schedule's browser steps run
  unattended before the model's first step, from an allowlist of steps.
- **Teach a task from the owner's own steps** (`teach.py`): the owner works
  in the tab and the steps become a skill whose lines hold no field value.
- **Vault fill in the browser** (`safety.py`, task 310): a saved password is
  typed into the page without the model seeing it, and nothing is read back.
- **Payment guard for page scripts** (`payment_guard.py`): a click a page
  script makes itself meets the same payment ask as a click of
  `browser_act`.
- **Extensions** (`extensions.py`, `tools/browser_extensions.py`): an
  unpacked extension loads into Max's Chrome after an `install` and
  `persistence` approval, and is gone at the next start.
- **Owner input into the live view** (`remote_input.py`): the owner clicks,
  scrolls and types into the held page from the Mac or the iPhone, and no
  typed text is kept.
- **Ref marks on the model's screenshot** (`labels.py`): the picture a model
  gets carries the snapshot's refs on at most `MARK_CAP` elements.
- **A shown page with its files written in** (`tools/page_files.py`): a page
  in the workspace is shown whole, sandboxed, with the files it names.
- **Crash cleanup of tabs** (`ledger.py`): the next process closes the tabs
  a process that did not end cleanly left behind, and no others.

## Live checks on the owner's Mac

These are run by the lead on the owner's Mac, with the owner's consent, one
row at a time. Every row starts from a fresh run and a page the owner names.
The gate wording is what the approval card should show.

| # | Check | Site | Steps | What the gate should ask | Result |
| --- | --- | --- | --- | --- | --- |
| 1 | Sign in with a saved password | a site the owner is signed in to | open the sign-in page, let the run fill the saved password, submit | Send, with the site named | not run |
| 2 | Fill a sign-up form | a site the owner names, a test account | open the form, fill every text field, stop before submit | Send only at the submit click | not run |
| 3 | Pass a checkbox captcha | a site that shows one | let the run find the check and press it | browsed web, with the check named | not run |
| 4 | Pass a Press & Hold check | Fiverr or another site that uses one | let the run hold the button until it clears | browsed web, with the check named | not run |
| 5 | Upload a file to a form | a site with a file input | choose a file the run downloaded, upload it | Send, with the file's full path and size | not run |
| 6 | Attach a photo in a social composer (draft only, never post) | a social site the owner is signed in to | open the composer, attach a photo, leave the draft | Send, with the file's full path and size | not run |
| 7 | Send a message in a web messenger | a messenger, to the owner's own second account | open the thread, type the message, send | Send, with the recipient named | not run |
| 8 | Accept a cookie banner | a site with a banner | let the run accept the banner | browsed web, with the button named | not run |
| 9 | Reject a cookie banner | a site with a banner | let the run reject the banner | browsed web, with the button named | not run |

## Not checked

No row of the live list was run. This note was written from source only: no
browser was opened and no page was clicked in the Linux VM that wrote it. The
gap table says what the code contains, not what works on the owner's Mac.

## Update (task 559)

Three rows above are now present, ported from Dot as cited in the code:
ref marks on the model's screenshot (`browser/labels.py`, at most
`MARK_CAP` badges from the latest snapshot), crash cleanup of tabs
(`browser/driver/ledger.py` with `tab_ledger.py`: the next process closes
only the tabs a process that did not end cleanly left), and a shown page
with its files written in (`agent/tools/page_files.py`: `present_page`
shows a workspace page whole and sandboxed, refusing paths outside the
workspace).
