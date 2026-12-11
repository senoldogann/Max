# Browser automation with live view

Research for Task 3: how Max drives a web browser autonomously on the owner's
Mac while the owner watches live from the Mac or the iPhone, and can take over
mid-task.

## Recommendation in one paragraph

Drive a **headed, dedicated Chrome/Chromium profile** from the Mac agent
process. Use **Playwright as the high-level driver** (locators, auto-waiting,
frames, dialogs, downloads) and drop to a **raw CDP session on the same page**
for the parts Playwright does not expose: `Page.startScreencast` for the live
view and `Input.dispatch*` for remote human input. Read pages primarily as a
**pruned accessibility/DOM snapshot with indexed interactive elements**, and
take a screenshot only when the snapshot is ambiguous or the content is visual.
Stream the live view as CDP screencast JPEG frames to the iPhone over the
existing Mac–iPhone link, with an explicit agent/human control state machine
for takeover. Do not build the browser on `WKWebView` and do not automate
Safari; both lose on logins, input fidelity, and live view, for reasons below.

## 1. Options compared

### Playwright (or raw CDP) on a dedicated Chrome/Chromium profile

- **Reliability.** Playwright's value over raw CDP is not launching the browser;
  it is the waiting and targeting machinery: locators re-resolve against the
  live DOM, actions auto-wait for actionability (visible, stable, enabled,
  receiving events), and frames/popups/downloads/dialogs are first-class.
  Reimplementing that on raw CDP is where home-grown drivers rot. Playwright
  still exposes raw CDP per page via `browserContext.newCDPSession(page)`
  (Chromium only), so nothing is lost by layering: use Playwright for actions,
  CDP for screencast and low-level input [3].
- **Raw CDP alone** is a JSON-over-WebSocket protocol with hundreds of commands
  across 40+ domains. It is explicitly not a stable public API: "CDP is not a
  public or supported API for Chrome, and it does not guarantee backwards
  compatibility" [4]. That argues for isolating CDP use to a small, tested
  surface (Page screencast, Input, maybe Target) behind Max's own interface,
  whether or not Playwright sits above it.
- **Logins/cookies.** A persistent context (`launchPersistentContext` with a
  `userDataDir`) keeps cookies, local storage, and login state on disk between
  runs, so the owner logs in once per site in the Max profile and the agent
  reuses the session. Playwright's own MCP server defaults to exactly this
  model: a persistent profile directory per workspace, one browser at a time
  [2]. The profile must be **dedicated to Max**, not the owner's everyday
  Chrome profile: since Chrome 136, `--remote-debugging-port` /
  `--remote-debugging-pipe` are ignored for the default user data directory,
  and a non-standard directory is required — Chrome's stated reason is that a
  separate directory uses a different encryption key, protecting the real
  profile's data [1]. So "attach to the owner's logged-in Chrome" is no longer
  a supported path anyway; a Max-owned profile the owner deliberately logs
  into is both the secure and the only reliable design. It also bounds blast
  radius: the agent can only reach accounts the owner signed into that profile.
- **Which binary.** Branded Google Chrome (`channel: "chrome"`) behaves most
  like the browser sites expect (codecs, Widevine, passkey UX, update cadence)
  but auto-updates under the agent and removed some extension side-loading
  flags. Playwright's bundled Chromium is version-pinned with the Playwright
  release, which makes automation reproducible, at the cost of a second
  browser download and occasional site friction (missing proprietary codecs).
  Recommendation: default to bundled Chromium for reproducibility, allow
  `channel: "chrome"` as a setting; the driver code is identical either way.
  Chrome for Testing is the third option Chrome itself recommends for
  automation scenarios [1].
- **Bot detection.** No option makes automation invisible, and Max should not
  try to defeat site protections (no stealth patching). A checkbox human
  check in the owner's own Chrome is pressed like a person would and the work
  carries on (see `captcha-handling.md`); image or drag puzzles, blocks, and
  login walls stay the owner's.
  What legitimately helps is behaving like a real, headed browser on the
  owner's own machine and network: real rendering, real profile with history,
  human-plausible pacing, and — decisively — a human takeover path when a site
  asks for one (section 4). Headless mode is the most detectable and also
  removes the Mac live view, so run headed; if the window must not steal focus,
  keep it on its own Space / minimized-but-rendering and verify rendering
  continues (headed Chrome throttles occluded windows; test this).
- **Speed.** Actions are local IPC; the bottleneck is page load and model
  latency, not the driver. Snapshot reads (section 3) are one evaluate call,
  far cheaper than screenshot-plus-vision per step.

### WKWebView inside the app

Attractive because it is native, embeddable in the Mac app's own window, and
`WKWebsiteDataStore` gives persistent per-profile cookie storage [6]. It fails
as the agent's browser:

- **No automation surface.** There is no CDP/WebDriver equivalent. Control is
  `evaluateJavaScript` plus injected user scripts; clicks and typing must be
  synthesized in JS, producing untrusted events (`isTrusted == false`) that
  many sites and frameworks ignore or treat differently, and real keyboard
  input, file pickers, downloads, permission prompts, and multi-tab flows all
  become hand-built special cases.
- **No browser chrome.** No tabs, extensions, password-manager autofill,
  passkey flows as users know them, or address bar. The owner logging into
  sites inside a web view is a worse and less trusted experience than a real
  browser window, and some identity providers block embedded web views outright.
- **Live view is the one win** — the view is already in Max's window on the
  Mac, and `takeSnapshot` can grab frames — but that does not compensate.
  Apple itself warns: "Avoid using a web view to build a web browser" [7].

Keep `WKWebView` for what it is good at: rendering previews, docs, or
OAuth-style pages inside Max's UI — not as the agent's hands.

### Safari automation

Safari ships `safaridriver`, a native WebDriver implementation; it is off by
default and enabled once with `safaridriver --enable` [5]. Problems for Max:

- WebDriver is a test protocol: command/response, no screencast, no rich
  event stream, weaker waiting semantics than Playwright. Live view would
  need ScreenCaptureKit (section 2) plus a separate input path.
- Sessions run in isolated automation windows rather than the owner's normal
  Safari profile, so the "log in once, reuse" model does not carry over the
  way a dedicated Chrome profile does, and only one session attaches at a time.
- Playwright's WebKit build is not Safari: no Safari profile, no iCloud
  Keychain autofill, no extensions. It answers "does this page work in
  WebKit", not "act as the owner on the web".

Safari automation is a compatibility-testing tool, not an agent runtime.
Skip it. (If a future Safari release exposes a supported agent interface,
revisit; the driver interface below keeps that possible.)

### Summary table

| Criterion | Playwright + CDP, dedicated profile | Raw CDP only | WKWebView | Safari/WebDriver |
|---|---|---|---|---|
| Action reliability | High (auto-wait, locators) | Build it yourself | Low (synthetic JS events) | Medium (test protocol) |
| Login persistence | Yes, Max-owned profile | Yes, same profile | Cookies only, no autofill/passkeys UX | No (isolated session) |
| Live view | CDP screencast built in | CDP screencast built in | Native view + snapshots | ScreenCaptureKit only |
| Human takeover | Same window; CDP input forwarding | Same | Native, but agent input is fake | Automation window fights the human |
| Bot-detection posture | Headed real browser, own network | Same | Embedded-webview signals | Automation-window signals |
| Maintenance | Playwright absorbs protocol churn | Max absorbs CDP churn | Max builds a browser | Apple-paced, limited |

## 2. Live view: CDP screencast vs ScreenCaptureKit

**CDP `Page.startScreencast`** streams viewport frames as
`Page.screencastFrame` events: base64 JPEG or PNG, with `format`, `quality`,
`maxWidth`/`maxHeight`, and `everyNthFrame` controls; each frame must be
acknowledged with `Page.screencastFrameAck` (bounded by `maxFramesInFlight`)
before more are sent [8]. Properties that matter:

- Frames are produced when the page changes, not on a fixed clock — a static
  page costs almost nothing, which suits agent browsing (long reads, short
  bursts of motion).
- It captures the **page viewport only**: no browser chrome, no other windows,
  no desktop. That is a privacy feature for the iPhone stream and matches what
  "watch the agent browse" means. The trade-off: native dialogs (file picker,
  permission prompt, HTTP auth) are outside the viewport and will not appear —
  the UI must surface those as state ("waiting on a system dialog on the Mac")
  rather than a frozen frame.
- The ack mechanism is built-in backpressure: if the phone or link is slow,
  frames pace themselves instead of queueing stale images. Acknowledge
  immediately on receipt and drop frames in a bounded queue; never ack after
  slow processing.
- Cost is JPEG-per-frame. As a planning estimate to verify by measurement:
  a 1280×720 quality-60 frame of a typical page is roughly 80–150 KB, so
  5 fps ≈ 3–6 Mbit/s and 10 fps ≈ 6–12 Mbit/s before transport overhead.
  On a tailnet/LAN that is fine; it is not fine as an always-on stream.
  Mitigations: cap at ~5 fps and 1280 px wide for the phone, lower quality
  while scrolling, pause when the phone app is backgrounded, and send a single
  fresh frame on state changes instead of a continuous stream when the agent
  is idle. If measurement shows this is too heavy, the upgrade path is
  transcoding frames to H.264 on the Mac (VideoToolbox) — an order of
  magnitude less bandwidth — but that is encoder plumbing to add only if the
  numbers demand it.

**ScreenCaptureKit** (`SCStream` with an `SCContentFilter`, e.g.
`desktopIndependentWindow` for one window) streams real window/display
content as `CMSampleBuffer`s with fine-grained source selection [9]. It is the
right tool for the **computer-use** live view (whole desktop, any app) and it
can capture the Chrome window including chrome and dialogs. Costs: Screen
Recording TCC permission, a Swift-side capture pipeline, hardware encoding to
be bandwidth-sane, and it captures whatever else is in that window. For the
browser specifically it is strictly more machinery for a worse-scoped picture.

**Decision:** CDP screencast for the browser live view; ScreenCaptureKit
belongs to the computer-use layer (Task 2), and the two can share the
phone-side player and transport. On the Mac itself, live view is free: the
headed Chrome window is right there; Max's Mac UI should show status, current
URL/action, and a "bring browser to front" control rather than re-rendering
frames it already has on screen.

Latency budget: screencast frame → ack → relay over tailnet → phone decode is
dominated by JPEG encode and network RTT, typically well under a second on a
LAN tailnet; that is plenty for watching and for tap-to-takeover, and it is
not a remote-desktop-grade interactive stream — which is fine, because
takeover input (below) is discrete clicks/keys, not mouse-move streams.

## 3. How the agent reads pages

Screenshot-per-step is the expensive, slow default: large images, vision-model
latency, coordinate guessing. The fast, cheap loop used by current open-source
browser agents is a **structured snapshot**: one atomic read of the page that
returns visible interactive elements with role, accessible name, value, and
geometry, each given a short index the model can act on [10]. Concretely for
Max:

1. **Primary: accessibility-tree snapshot.** Playwright's aria snapshots
   serialize the accessibility tree (roles, names, states, text) as compact
   YAML [11]; Max should generate its own pruned variant — interactive and
   meaningful nodes only, stable indices (`e12`), bounding boxes attached —
   rather than shipping the raw tree. Prune hard: a dense page's full tree can
   still be tens of thousands of tokens.
2. **Act by index, resolve to a locator.** The model says `click e12`; the
   driver maps the index back to the element captured in that snapshot and
   re-validates (still attached, visible, same role/name) before acting via
   Playwright. Indices are valid only for the snapshot that issued them;
   after any navigation or DOM mutation, re-snapshot. Never let the model
   emit CSS selectors or raw coordinates as the primary path.
3. **Diff, don't resend.** After an action, return what changed (new/removed/
   changed nodes, URL, title) plus a fresh index map when structure changed
   materially. This is where most token savings live in long tasks.
4. **Screenshot on demand.** Canvas apps, maps, charts, image-heavy pages,
   visual verification ("did the layout break?"), and snapshot/model
   disagreement. Also feed the model the same screencast frame the human sees
   when it asks "what does this look like" — one capture path, two consumers.
5. **Text extraction for reading.** When the task is to read (article, docs,
   search results), return cleaned main-content text, not the interactive
   snapshot.

Frames and shadow DOM: Playwright locators pierce open shadow roots and
address frames explicitly; the snapshot builder must walk frames and mark
which frame each element belongs to, or iframe-heavy sites (payments, embeds)
will silently vanish from the model's view.

## 4. Human takeover and hand-back

Takeover is a designed state, not an error path. Model it explicitly:

- **States:** `agent` (agent acting, human watching), `human` (human acting,
  agent paused), `blocked` (agent stopped on login, an image or drag puzzle,
  a block, or a confirmation and requested the human). Exactly one actor
  dispatches input at a time; the driver enforces this, not the prompt.
- **Triggers to request takeover:** login wall or expired session, an image
  or drag puzzle, a block, passkey/2FA prompt, payment confirmation, or the
  model reporting it is stuck. A checkbox human check is pressed first
  (`browser_check`); the agent stops *before* attempting credentials, image
  or drag puzzles, blocks, or login walls, notifies (Mac UI + phone), and
  shows the live frame with the reason.
- **On the Mac:** bring the Chrome window to front; the owner just uses it.
  The agent must not fight for focus or dispatch input while in `human`.
- **From the iPhone:** forward taps/keys as CDP `Input.dispatchMouseEvent` /
  `Input.dispatchKeyEvent` / `Input.insertText` in viewport coordinates,
  mapping phone touch points through the screencast frame's scale and scroll
  offsets [8]. Discrete events only; no pointer-move streaming. Text entry
  via `insertText` avoids keyboard-layout issues; special keys via
  `dispatchKeyEvent`. Password fields: the human types on the phone, the
  characters transit the tailnet link to the Mac — never log them, never put
  them in the model's context, and mask them in any recording. Prefer
  takeover on the Mac for credentials when available.
- **Hand-back:** explicit "done, continue" from the human (plus a timeout
  that leaves the task paused, not resumed). On resume the agent re-snapshots
  and re-reads URL/title before acting — the page it left is not the page it
  returns to — and summarizes what changed in its own trace.
- **Safety rails:** a visible "agent is controlling this browser" indicator
  in Max's UI (and the profile is visibly Max's, e.g. distinct theme/name);
  a hard stop that immediately revokes agent input; per-site or per-action
  confirmation for irreversible actions (purchases, sends, deletes) decided
  by policy outside the model. The CDP endpoint itself is full browser
  control: keep it on a pipe or loopback only, never exposed on the tailnet;
  the phone talks to Max's authenticated Mac–iPhone channel, and Max
  translates to CDP locally.

## 5. Recommended architecture

```text
Mac agent process
  BrowserDriver (Max interface: navigate, snapshot, act, screenshot, takeover)
    Playwright (persistent context, dedicated profile dir, headed)
      Chromium/Chrome  ── CDP session per page
                            ├─ Page.startScreencast ─► frame relay ─► iPhone
                            └─ Input.dispatch*     ◄─ takeover input ◄─ iPhone
  Snapshot builder (a11y tree + geometry, indexed, diffed) ─► model
```

- Keep Playwright/CDP behind a narrow `BrowserDriver` interface so the
  runtime choice (Node sidecar vs Python vs Swift-bridged) and a future
  Safari/agent-interface option stay open. Playwright's first-class clients
  are TypeScript and Python; if the Mac agent is Swift, run the browser
  driver as a small local sidecar process speaking to the agent over IPC —
  do not reimplement CDP in Swift to avoid a process boundary.
- One profile, one browser, a small number of tabs; serialize agent actions.
  Parallel tabs are a later optimization, not a v1 need.
- Persist: profile directory under Max's app support, with the same backup/
  exclusion care as other credential-bearing data; task traces (URL, action,
  snapshot diff, frame thumbnails) for audit, with credential-entry periods
  excluded.

### Open questions to settle by prototype, not debate

1. Occluded/minimized headed Chrome: does screencast keep producing frames at
   acceptable rate when the window is on another Space or behind Max's window?
2. Measured screencast frame sizes/fps on real sites vs the estimate above;
   decide JPEG-only vs H.264 transcode from data.
3. Bundled Chromium vs branded Chrome: login/passkey success rate on the
   owner's real sites in the dedicated profile.
4. Snapshot size on the owner's heaviest sites after pruning; token budget per
   step and diff effectiveness.

## Sources

1. Chrome for Developers, "Changes to remote debugging switches to improve
   security" — https://developer.chrome.com/blog/remote-debugging-port
2. Playwright, "Profile & State" (persistent profile model) —
   https://playwright.dev/mcp/configuration/user-profile
3. Playwright, "CDPSession" — https://playwright.dev/docs/api/class-cdpsession
4. Chrome DevTools Protocol viewer, scope/support note —
   https://chromedevtools.github.io/devtools-protocol/
5. Apple, "Testing with WebDriver in Safari" —
   https://developer.apple.com/documentation/webkit/testing-with-webdriver-in-safari?language=objc
6. Apple, "WKWebsiteDataStore" —
   https://developer.apple.com/documentation/webkit/wkwebsitedatastore
7. Apple Human Interface Guidelines, "Web views" —
   https://developer.apple.com/design/human-interface-guidelines/web-views
8. Chrome DevTools Protocol, "Page" domain (startScreencast, screencastFrame,
   Input references) — https://chromedevtools.github.io/devtools-protocol/tot/Page/
9. Apple, "ScreenCaptureKit" —
   https://developer.apple.com/documentation/screencapturekit
10. Browser Use, Jev Ultrafast (atomic DOM snapshot, indexed elements) —
    https://theresanaiforthat.com/company/browser-use/open-source/jev-ultrafast/
11. Playwright, "Aria snapshots" — https://playwright.dev/python/docs/aria-snapshots
