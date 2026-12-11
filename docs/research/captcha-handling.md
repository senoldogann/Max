# Captcha handling: how Dot passes one, why Max avoids one, and the smallest change

Research for Task 176. Nothing in this file changes product code.

The question is narrow: a checkbox CAPTCHA ("I'm not a robot", Turnstile, a "Press & Hold" button) sits
between Max and the page the owner asked for. Dot, the same author's other agent, presses it and carries on.
Max stops. This file reads both codebases, records what each one does, and proposes the smallest set of changes
that would let Max press the checkbox in the owner's own Chrome profile - with the parts that must stay with
the owner listed at the end.

**How the claims here were checked.** Every statement about Dot and Max is a `file:line` in the two repos at
the commits below, or a command output quoted where it matters. Where a claim could only be checked by running
something that this machine cannot run, it is marked **not verified** and the reason is given with the command
that failed. The live run of `google.com/recaptcha/api2/demo` under Max's own driver is in that group
(§2.5).

| Repo | Commit read | Location in this workspace |
| --- | --- | --- |
| `senoldogann/Dot` | `f220a1e` | `dotrepo/` |
| `senoldogann/Max` | `fded775` (`origin/main`) | `task176/` |

---

## 1. How Dot passes a human check

Dot's answer is written down twice: as a policy (`docs/captcha.md`) and as an instruction the model reads
(`src/dotagent/agent/prompt.py:355-360` and `:443-446`, plus the built-in skill
`src/dotagent/skills/builtin/captcha/SKILL.md`, whose `description` at line 3 is the trigger the model matches
on). The code behind the policy is one module, `src/dotagent/browser/human_check.py`, reached through one tool,
`browser_captcha` (`src/dotagent/tools/browser.py`).

### 1.1 Engine and profile

Playwright is the driver, on a persistent Chrome profile, not a CDP script of its own:

- `src/dotagent/browser/session.py:1427-1445` starts Chrome with
  `playwright.chromium.launch_persistent_context(user_data_dir=config.profile_dir, channel=config.channel,
  headless=config.headless, ...)`. The profile directory is either Dot's own user data directory or, in
  `mode = "attach"`, the data directory of a Chrome the owner already runs
  (`session.py:1189`, `session.py:1361`).
- There is a CDP path, but it is the *attachment* path, not the driving path: in `mode = "attach"` Dot connects
  to the owner's running Chrome over the debugging port and drives the tab there
  (`session.py:4`, `session.py:1361`, `_attach` at `session.py:1693-1753`). A CDP session is also opened for the
  one thing Playwright does not expose - the live view's screencast (`Page.startScreencast` over
  `page.context.new_cdp_session(page)`, `session.py:4078-4100`).
- So: real Chrome profile yes, Playwright yes, CDP for attachment and screencast only. No custom page protocol
  client, no injected "stealth" script anywhere in the tree.

### 1.2 Launch flags

`src/dotagent/browser/session.py:336-345`:

```python
_LAUNCH_ARGS: list[str] = [
    "--disable-blink-features=AutomationControlled",
    "--no-first-run",
    "--no-default-browser-check",
    HIDE_CRASH_BUBBLE,
]
_PLAYWRIGHT_SWITCHES_LEFT_OUT: list[str] = ["--enable-automation", "--disable-extensions"]
```

and they are passed as

```python
ignore_default_args=[*_PLAYWRIGHT_SWITCHES_LEFT_OUT, *playwright_defaults_to_drop(keychain)],
args=[*_LAUNCH_ARGS, *keychain_switches(keychain), *devtools_switches(config.debug_port)],
```

(`session.py:1444-1445`). Two of Playwright's default switches are dropped - the one that turns the automation
flag on (`--enable-automation`) and the one that would disable the owner's extensions - and one blink feature
that announces automation is turned off. That is the whole of Dot's "stealth": three switches, all of them the
difference between "a browser Playwright started" and "a browser that does not advertise Playwright". No
`navigator.webdriver` override, no canvas or audio noise, no user-agent rewrite.

### 1.3 Input: DOM level, not CGEvent

Every press is a Playwright `page.mouse` call, which reaches Chrome as a real input event through CDP's input
domain - not a Cocoa `CGEvent`, and not a `element.click()` on the DOM:

- the checkbox press: `await page.mouse.move(x, y)` then `await page.mouse.down()`
  (`human_check.py:615-616`);
- the "Press & Hold" path keeps the button down and moves the pointer by one pixel after 0.35 s, so a widget
  that watches for a moving pointer while it is held sees one (`human_check.py:619-623`);
- `browser_act`'s pixel actions use the same calls: `drag_at` is `page.mouse.move(...)` /
  `page.mouse.down()` / `page.mouse.move(to_x, to_y, steps=_DRAG_MOVES)` / `page.mouse.up()`
  (`driver.py:1843-1855`), and `click_at` is a move and a click at a CSS pixel (`driver.py:1858-1864`).

`CGEvent` exists in Dot too, but only for driving the Mac's desktop apps
(`src/dotagent/desktop/input.py:1`), never for the browser. So the answer to "CGEvent or DOM click" is:
Playwright mouse events at CSS-pixel coordinates in the main frame's viewport - the level below the DOM, above
the OS.

### 1.4 Frames, and how the reCAPTCHA frame is reached

The check usually lives in a cross-origin iframe, which is why a tool that only reads the top document misses
it. Dot reads every frame:

- `find_checks` walks `page.frames` and runs one probe script in each with
  `asyncio.wait_for(frame.evaluate(_PROBE), _PROBE_TIMEOUT_S)` (`human_check.py:373-384`);
- a frame that cannot be read makes the reading `unreadable` when it is the page itself, a frame that showed a
  check a moment ago, or a frame whose URL matches a widget
  (`_WIDGET_URL` = `hcaptcha.com|recaptcha|challenges.cloudflare.com|turnstile`, `human_check.py:57-70`,
  used at `:370`);
- coordinates are translated back to the main frame's viewport with `frame.frame_element()` and the element's
  box (`human_check.py:349`, `:556`), and the module docstring states the contract the model relies on: boxes
  are CSS pixels of the main frame's viewport, "the coordinates `page.mouse` and `browser_act click_at` take"
  (`human_check.py:1-11`).

That is how a checkbox inside `www.google.com/recaptcha/api2/anchor` gets pressed from the page's own
coordinate space.

### 1.5 Timing and the shape of the press

The press is not "click and sleep". The constants at `human_check.py:35-45` and the loops that use them:

- the widget is read again every 120 ms (`_POLL_S = 0.12`, `:35`) until it clears, so a widget that says it is
  done in under a second is caught in the same call (`_poll`, `human_check.py:452-469`);
- a hold is capped at 6 s (`_HOLD_MOST_S = 6.0`, `:37`; used at `:609`), and ends early when the widget stops
  asking to be held (`_HOLD_WORDS` at `:282`, checked at `:632`);
- before pressing, the page is read once more and the check must still be where it was read, must have stopped
  moving (up to 6 reads of 120 ms), and must be the element actually under the pixel -
  `document.elementsFromPoint` in the check's own frame, and the `<iframe>` itself in every document above it
  (`_confirm_press`, `human_check.py:569-597`; the pointer is nudged one pixel a third of a second into the
  hold, `:620-623`);
- what still needs eyes comes back as the widget's own picture at twice its size (`_CROP_SCALE = 2.0`, `:41`,
  crop at `:490`), with the box and the Verify button's box, so the model can press tiles by pixel with
  `click_at` or drag with `drag_at`.

### 1.6 The instruction that keeps the model from giving up

Two places, and both are plain text the model reads every turn:

- system prompt, `src/dotagent/agent/prompt.py:355-360`: "A human check ... is part of the work, not a reason to
  stop or to ask: call `browser_captcha` first, before any screenshot ... The owner has told you to solve it
  without asking him; after three ways that fail, say what is left and keep the tab open." The desktop section
  repeats it at `:443-446`.
- the skill's trigger line (`SKILL.md:3`) says the same, so the instruction is attached to the capability, not
  only to the general prompt.

The tool's own result text closes the loop: a check that was not passed comes back as a sentence saying what to
do next, not as an error (`render_human_check`, `src/dotagent/tools/browser.py:1108-1161`; for example "Pick the
tiles with `browser_act click_at` ... then call `browser_captcha` again"). And a press that would land on
something the snapshot flags as sensitive is refused by name rather than silently
(`_refuse_a_flagged_press`, `tools/browser.py:1163-1190`).

So the answer to "is there an instruction that says don't give up, click" is yes, in the system prompt, in the
skill description, and in the tool's result text - three layers, none of them optional.

### 1.7 Boundaries Dot keeps even while pressing

`docs/captcha.md` ("What it is not") states them and the code matches: the check is solved in the owner's own
session by looking at it, no image or token leaves the Mac, no solving service, no account creation or spam, and
a Cloudflare block ("Sorry, you have been blocked", a Ray ID, no checkbox) is reported rather than hammered. The
three-attempt limit and "leave the tab open and say what is left" are in both the policy and the prompt
(`prompt.py:359-360`).

---

## 2. Why Max avoids it

Max has no CAPTCHA code at all. The grep that establishes this:

```
$ grep -rn -i "captcha" task161/engine/src
(no output)
```

The only mentions in the repository are in the research note that argued for the current design:
`docs/research/browser-use.md:64` ("no stealth patching, no CAPTCHA solving") and `:226-232`, where a CAPTCHA is
listed as a trigger to hand the browser to the owner: "The agent stops *before* attempting credentials or
challenges". That is not an accident of implementation; it is a written design decision, and the code reflects
it exactly. The avoidance is the sum of the four items below.

### 2.1 There is no tool that could press the check

Max's browser surface is three tools, `engine/src/maxd/agent/tools/browser.py:105-113`:

```python
_spec("browser_navigate", "Open a web page and read it.", _Navigate)
_spec("browser_look", "Read the current web page.", _NoArguments)
_spec("browser_act", "Batch up to ten steps. Send any risky step on its own.", _Act)
```

and the steps `browser_act` accepts are `click, type, press, select, scroll, wait_for`
(`engine/src/maxd/browser/driver/types.py:9`). There is no coordinate click, no drag, no "find the widget and
press it" call, and no way to hold a button down. The one action that could in principle hit the checkbox is
`click` on a ref, executed as `locator.click(timeout=timeout_ms)`
(`engine/src/maxd/browser/driver/act.py:209-211`).

That is enough for a checkbox that the snapshot exposes with a ref - Max's snapshot pipeline does carry iframe
content and measures it against the iframe it stands in (`engine/src/maxd/browser/snapshot/nodes.py:4-5`,
`viewport.py:111-141`, and the fixture at `engine/tests/unit/browser/test_snapshot_text.py:20` shows
`- iframe [ref=e9] [box=0,450,400,100]:` with its children). But it is not enough for the second half of the
job: after the click there is nothing that reads the widget again until it clears, nothing that holds a
"Press & Hold" button down, and nothing that presses an image tile by pixel once the grid appears. A single
`locator.click` is a fire-and-forget step; Dot's 120 ms poll loop (`human_check.py:452-469`) is what turns one
click into "the check passed".

**Not verified:** whether `aria-ref` clicks into the reCAPTCHA anchor actually register on
`google.com/recaptcha/api2/demo` under Max's driver. The attempt to run it is in §2.5 and it did not start a
browser on this machine.

### 2.2 Nothing in Max's prompt says a human check is part of the work

Max's system prompt is assembled from a four-line base prompt and two owner-editable files
(`engine/src/maxd/agent/prompt.py:1-22`):

- `BASE_SYSTEM_PROMPT` (`prompt.py:9-14`) says who Max is, to answer briefly, and that conversation history is
  not instructions. It says nothing about browsing, and nothing about human checks.
- `defaults/SOUL.md` is 10 lines of persona ("Be resourceful before asking", "You're a guest in someone's
  life"); `grep -i "captcha\|human check\|browser" defaults/SOUL.md` returns nothing.
- The tool descriptions are one line each (`browser.py:105-113`).

Compare Dot, which spends six lines of its prompt on exactly this (`prompt.py:355-360`). A model reading Max's
prompt gets no signal that a checkbox is passable and is told elsewhere (SOUL.md) to "come back with answers,
not questions" - and its own research note says the agent stops before a challenge. The predictable result is
the reported behaviour: the model treats the check as a wall, reports it, or tries another route.

### 2.3 The gate is not what stops it

`browser_act` sends each step through the approval gate (`browser.py:216-246`, `Gate.check` per target), and a
gate refusal would surface as "Max did not allow this action". Nothing in the gate's vocabulary classifies a
captcha click as a distinct risky category - the only "verification" words in the vocabulary are about sending a
login or verification *code* to the owner (`engine/src/maxd/agent/gate/vocabulary.py:122-124`). So the model
would not be refused; it simply has no reason or tool to try.

### 2.4 The browser advertises automation

Max launches branded Chrome, headed, on its own profile - `BrowserConfig.channel = "chrome"`,
`headless = False`, profile from settings (`types.py:43-52`, `:66-68`) - and calls
`launch_persistent_context(user_data_dir=..., channel=..., headless=..., chromium_sandbox=...)`
(`session.py:106-115`) with **no** `args` and **no** `ignore_default_args`. Playwright's own defaults therefore
apply, including `--enable-automation` - the switch Dot explicitly removes (`session.py:344` in Dot). Whether
that switch matters on a given widget is the widget's business, but it is the one difference between the two
browsers on this axis, and it costs one line to remove.

**Not verified:** `navigator.webdriver` as seen inside Max's Chrome. Measuring it needs the browser to start,
which this machine could not do (§2.5).

### 2.5 The live run that was attempted, and why there is no output

The plan was to drive `https://www.google.com/recaptcha/api2/demo` with Max's own driver code in headless
Chromium and record what `aria_snapshot` shows and what a ref click does. The page is reachable from this
machine and the dependencies install, but the browser cannot start here:

```
$ curl -s -o /dev/null -w "%{http_code}" https://www.google.com/recaptcha/api2/demo
200

$ cd task161/engine && uv sync --frozen            # ok
$ uv run playwright install chromium               # ok: chromium-headless-shell 159.0.8154.6

$ uv run python /tmp/maxcheck.py
playwright._impl._errors.TargetClosedError: BrowserType.launch: Target page, context or browser has been closed
... chrome-headless-shell: error while loading shared libraries:
    libglib-2.0.so.0: cannot open shared object file: No such file or directory

$ ldd .../chrome-headless-shell | grep "not found" | wc -l
20          # libglib-2.0.so.0, libnss3.so, libgbm.so.1, libatk-1.0.so.0, libX11.so.6, ...

$ uv run playwright install-deps chromium
sudo: The "no new privileges" flag is set, which prevents sudo from running as root.
Failed to install browser dependencies
```

So: no system Chrome, and the 20 missing shared libraries cannot be installed without root, which the sandbox
refuses. There is also no model provider configured for maxd on this machine
(`env | grep -ci "anthropic\|claude\|openai"` → `0`), so even with a browser the second half of the run - what
the model *does* when it sees the check - could not be reproduced. Everything in §2.1-§2.4 is read from the
code; nothing here is a guess about how the model behaves in a live session, and nothing about the demo page's
behaviour under Max's driver is claimed.

---

## 3. The smallest change that lets Max press the checkbox

The target is one thing: when a page in the owner's own Chrome shows a checkbox CAPTCHA, Max presses it the way
a person would, in the owner's own session, and carries on - and when the check turns into a picture puzzle or a
block, Max stops and says so. Four properties are kept on purpose, because they are what make this defensible
rather than evasion:

- **the owner's own profile**: the work happens in `settings.chrome_profile_dir` (`types.py:66-68`), the profile
  the owner already browses in. No fresh profile, no cookie transplant.
- **no fingerprint spoofing**: one launch switch removed (§3.4) at most. No JS overrides, no canvas noise, no
  user-agent rewriting - Dot's version of this line is three switches, and one of them is just "do not announce
  automation".
- **no solving service, no scale**: no image or token leaves the Mac; no retry storm, no proxy rotation, no
  account creation.
- **the owner keeps the puzzles**: an image grid, a drag puzzle or a Cloudflare block is reported with a picture
  and left alone after three honest attempts.

The work is five tasks. Each is independently shippable, and each names the test that proves it without a live
captcha.

### Task A - the prompt line

Add six lines to `BASE_SYSTEM_PROMPT` in `engine/src/maxd/agent/prompt.py` in Dot's words
(`Dot:src/dotagent/agent/prompt.py:355-360`): a human check is part of the work, not a reason to stop or to ask;
call the check tool first, before a screenshot; after three failed ways, say what is left and keep the tab open.
Nothing else in the prompt changes. Test: a unit test on `build_system_prompt` asserting the sentence is present
with the soul and memory sections appended in order, and a test that the line is in the base prompt and not only
in the default SOUL, since the owner can edit SOUL.

### Task B - `browser_check`: find, press, and wait in one call

Add one tool, `browser_check(timeout_s)` in `engine/src/maxd/agent/tools/browser.py`, backed by a new
`engine/src/maxd/browser/driver/check.py`: probe `page.frames` for hCaptcha, reCAPTCHA, Turnstile and a button
whose text asks to be pressed (`Press & Hold`, `Verify you are human`, `I'm not a robot`), press it with
`page.mouse` at the frame-corrected CSS pixel, poll every 120 ms until the widget is gone, checked, or says it
passed, and hold a "Press & Hold" button down (one 1 px nudge) for at most 6 s
(`Dot:src/dotagent/browser/human_check.py:35-45`, `:373-384`, `:602-636`). Return the outcome as text the model
can act on: `passed`, `challenge` (with the widget's box, tile count, Verify box and a 2x crop as an image),
`unreadable` (never `passed`), `none`. Tests: unit tests over local fixture pages served by the existing test
harness - a same-origin checkbox that clears on click, a cross-origin (two-port) checkbox, a "Press & Hold" that
only clears while the button is down, a page whose frame never answers (expect `unreadable`), and a page with no
check (expect `none`). No live captcha in CI.

### Task C - pixel press and drag in `browser_act`

Extend `StepAction` (`engine/src/maxd/browser/driver/types.py:9`) with `click_at` and `drag_at` (CSS pixels of
the main-frame viewport), execute them with `page.mouse` exactly as Dot does
(`Dot:src/dotagent/browser/driver.py:1843-1864`), and send them through the existing gate like any other step, so
a pixel that lands on something the last snapshot flagged still asks the owner. This is what makes the `challenge`
outcome actionable: tile presses for an image grid, a drag for a slider. Tests: fixture page with a canvas that
records the last mouse-down coordinate, asserting `click_at` lands within 1 px after a scroll and with a device
pixel ratio of 2; `drag_at` asserting down at A, up at B and at least one intermediate move; a gate test that a
flagged pixel is refused and asked about.

### Task D - stop announcing automation

Pass `ignore_default_args=["--enable-automation"]` in the `launch_persistent_context` call
(`engine/src/maxd/browser/driver/session.py:106-115`) and nothing else. No JS, no user-agent change, no
extension. Test: a unit test with a mocked `playwright.chromium` asserting the exact launch keyword arguments,
including the profile dir, `channel="chrome"`, `headless=False` and the one ignored default - so a later edit
that adds a stealth script or a second flag fails the test. This is where the change stops: no canvas/audio
spoofing, no `navigator.webdriver` override, ever.

### Task E - the handoff for what needs eyes

Make `browser_check` end in a defined state rather than a shrug: after three honest attempts, or immediately on
a picture grid, a Cloudflare block ("Sorry, you have been blocked", a Ray ID), or a login wall, it returns
`unfinished` with the widget's picture, its box and what was already tried, and leaves the tab open. That text is
the handoff the owner acts on in the live view. Tests: fixture pages for "blocked" and "still showing after three
presses", asserting the outcome is `unfinished`, that the tab is not closed, that the picture is returned, and
that nothing is retried after the third attempt.

### What stays with the owner, and why

- **Image and drag puzzles**: pressing a tile set or dragging a shape is the owner's call, and a wrong guess
  costs the site's trust in the whole profile. Max hands over the picture and the boxes; the owner presses.
- **Protection at scale**: no proxy rotation, no per-request profile switching, no retry storm, no account
  creation. One owner, one session, one attempt at a time - the rule Dot writes down in `docs/captcha.md`.
- **No solving service**: nothing is sent to a third party, and no token is bought. The check is solved by the
  owner or by pressing a box, not by a farm.
- **No fingerprint spoofing**: beyond removing `--enable-automation`, Max does not pretend to be a different
  browser. If a site decides Max is a bot after that, that is the site's answer and Max reports it.
- **No stealth for blocked sites**: a WAF block, a rate limit and a login wall stay walls; they are reported with
  what the page said, not worked around.
