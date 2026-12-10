# Max — Autonomous macOS Computer Use: Research and Recommendation

Date: 2026-12-10

Scope: Max (personal AI assistant, macOS + iOS only; Mac runs the agent, iPhone is a remote over
Tailscale, native Apple UI). This document covers the computer-use layer only. Browser use is a separate research
thread; it is mentioned here only where live view and window capture overlap. Assumptions: macOS 26 era as the design
target. Where a claim depends on a specific macOS version, the source is cited; several search results referenced
macOS 27 behaviour (e.g. renamed permission panes) from low-authority sites — those claims are flagged as unverified
and are **not** relied on below.

## TL;DR recommendation

1. **Build a small native Swift helper app (non-sandboxed, Developer ID-signed,
notarized, hardened runtime) that owns all TCC permissions and all OS interaction.** The agent loop (wherever it lives
— Swift, TypeScript, or Python) talks to it over a local IPC/MCP-style tool interface. Do not put
AX/CGEvent/ScreenCaptureKit calls in a Python/Node process spawned from a terminal or another app: TCC attribution
will attach to the wrong identity and grants will silently break (Section 2.3).
2. **Accessibility-tree-first, screenshot-second.** Observe via a pruned AX snapshot with
stable element refs; act by ref (`AXPress`, set value, focus) without moving the user's pointer or stealing focus
where the app allows it. Fall back to screenshot + coordinates (and OCR) only when the tree is empty, misleading, or
the surface is canvas/game/web-view. This is the pattern every serious open-source macOS agent converged on (Section
3), and it is dramatically cheaper per step than a vision loop (Section 4).
3. **Ship outside the Mac App Store.** A sandboxed app cannot post synthetic events to
other processes and cannot read other apps' UI trees in the way Max needs; there is no entitlement that fixes this.
Developer ID + notarization is the only viable distribution channel for the Mac side (Section 2.4). The iPhone remote
can be a normal App Store app.
4. **Live view is a separate pipeline from agent perception.** Stream the display to the
iPhone with ScreenCaptureKit → VideoToolbox H.264 (low-latency mode) over the tailnet at modest resolution/frame rate,
and draw a click-through overlay cursor + action highlights on the Mac. The model should almost never consume this
stream; it consumes AX snapshots and occasional stills.
5. **Safety is a product feature, not a prompt.** Pause/takeover/kill switch, per-app
allowlist, confirm gates for destructive/irreversible actions, hard refusal around secure input fields and system
permission prompts, and a full action log. The Accessibility grant is effectively "can do anything you can do at the
keyboard"; Max must be visibly narrower than the grant it holds.

---

## 1. Building blocks

### 1.1 Accessibility API (AXUIElement)

The Accessibility API is the interface VoiceOver uses; it is the only supported way to read and operate other apps' UI
semantically. Apple describes an accessibility object as providing its position in the hierarchy, its position on the
display, what it is, and what actions it can perform, and as sending notifications on state changes [1].

Core primitives (ApplicationServices / HIServices, C API usable directly from Swift):

- **Roots:** `AXUIElementCreateSystemWide()` (focused element, menu bar) and
`AXUIElementCreateApplication(pid)` (per-app root) [2][3].
- **Reading:** `AXUIElementCopyAttributeValue(element, attribute, &value)` for
`kAXRoleAttribute`, `kAXSubroleAttribute`, `kAXTitleAttribute`, `kAXValueAttribute`, `kAXChildrenAttribute`,
`kAXPositionAttribute`, `kAXSizeAttribute`, `kAXFocusedUIElementAttribute`, `kAXSelectedTextRangeAttribute`,
`kAXEnabledAttribute`, etc. `AXUIElementCopyMultipleAttributeValues` batches reads; parameterized attributes such as
`kAXBoundsForRangeParameterizedAttribute` map text ranges to screen rects [3].
- **Writing:** `AXUIElementSetAttributeValue` (e.g. set `kAXValueAttribute` on a text
field, set `kAXSelectedAttribute` on a row, move/resize windows via `kAXPositionAttribute`/`kAXSizeAttribute`). Check
settability with `AXUIElementIsAttributeSettable`.
- **Actions:** `AXUIElementCopyActionNames` + `AXUIElementPerformAction(element,
kAXPressAction)` — also `kAXShowMenuAction`, `kAXConfirmAction`, `kAXCancelAction`, increment/decrement, scroll
actions [2]. This actuates the control **without** synthetic mouse movement, often without activating the app.
- **Notifications:** `AXObserverCreate` / `AXObserverAddNotification` for
`kAXFocusedUIElementChangedNotification`, `kAXWindowCreatedNotification`, `kAXValueChangedNotification`,
`kAXUIElementDestroyedNotification`, etc. Useful for "wait until X appears" without polling screenshots.
- **Hit-testing:** `AXUIElementCopyElementAtPosition` maps a screen point back to an
element — the bridge from a coordinate click to a semantic element.
- **Trust check:** `AXIsProcessTrustedWithOptions` with
`kAXTrustedCheckOptionPrompt` [3].

Caveats that matter for an agent:

- Every attribute read is IPC into the target app, synchronous, and can hang until a
timeout (AXSwift's docs note a default around 6 s; set a shorter messaging timeout via
`AXUIElementSetMessagingTimeout`) [4]. A naive recursive walk of a big app (browser, IDE) is thousands of IPC round-
trips. Pruning and batching are not optional (Section 4.1).
- Tree quality varies wildly by app. Native AppKit/SwiftUI apps are usually good;
Electron apps expose a tree only if accessibility is enabled in the app and it is often shallow or web-content-shaped;
canvas, games, custom-drawn UIs, and many pro/creative tools expose almost nothing. One MCP project notes macOS 26
SwiftUI apps (e.g. Calculator) exposing empty button titles in AX, forcing screenshot + coordinates for those surfaces
[5] — treat per-app quirks as a permanent condition, not a bug to wait out.
- Web content inside Safari/Chrome appears in the AX tree as a large DOM-derived
subtree. It is usable but verbose; Max's browser layer should own web pages, and the computer-use layer should treat
browser windows as "app chrome + opaque content" except as a fallback.
- Secure text fields: values are not readable (by design), and synthetic typing into
secure-input contexts is dropped or restricted. One source claims `kAXValueAttribute` writes can still actuate in some
secure contexts where AppleScript typing cannot [6]; that claim is single-source and, even if true, Max should **not**
use it for credentials — see safety rules in Section 4.4.

### 1.2 ScreenCaptureKit

ScreenCaptureKit is Apple's high-performance capture framework: fine-grained selection of displays, apps, and windows,
delivering `CMSampleBuffer`s with metadata [7].

- `SCShareableContent` enumerates `SCDisplay`, `SCRunningApplication`, `SCWindow`.
- `SCContentFilter` selects what to capture: whole display (optionally excluding apps/
windows — e.g. exclude Max's own overlay), a single app, or `SCContentFilter(desktopIndependentWindow:)` for one
window even if occluded [8].
- `SCStream` + `SCStreamConfiguration` (width/height, `minimumFrameInterval`,
`queueDepth`, pixel format, `showsCursor`, `sourceRect` for cropping) delivers frames to an `SCStreamOutput` delegate
[8][9].
- `SCScreenshotManager.captureImage(contentFilter:configuration:)` grabs a single
still as a `CGImage` — the right API for agent perception screenshots; `SCStream` is for continuous video (live view)
[10].
- `SCContentSharingPicker` is Apple's recommended system UI for user-chosen sharing
[7]; for Max, programmatic filters are appropriate because the owner grants Screen Recording once and Max captures its
own desktop — but the picker is worth knowing about if a future "share only this window with the agent" mode is
wanted.

Practical notes:

- Capture requires the Screen Recording TCC grant; Apple's sample prompts on first run
and requires an app restart after granting [8]. Budget for that in onboarding.
- Window capture is the underrated feature: screenshot exactly the target window
(background, occluded, no overlap noise), crop/downscale, and the coordinate mapping back to screen space is a simple
affine transform. Several agents use window-isolated capture for exactly this reason [11].
- Exclude Max's own overlay/highlight windows from the agent's screenshots (content
filter exclusion), or the model will see its own cursor annotations and get confused. Conversely, for the human live
view, include them.
- Frame metadata (`SCStreamFrameInfo`, frame status) tells you whether a frame is
complete/idle — use it to avoid encoding unchanged frames for live view.

### 1.3 CGEvent input synthesis and event taps

Quartz Event Services is the low-level input layer [12]:

- **Synthesis:** `CGEventCreateMouseEvent` / `CGEventCreateKeyboardEvent` /
scroll-wheel events, posted with `CGEventPost(tap, event)`. Posting at `kCGHIDEventTap` is closest to the HID driver:
events pass through taps and trigger system shortcuts and hotkeys; `kCGSessionEventTap` is the usual choice for app-
level input [13]. `CGEventKeyboardSetUnicodeString` types literal text independent of keyboard layout; virtual
keycodes (`CGKeyCode`) are needed for shortcuts/special keys. `CGEventSetFlags` carries modifiers;
`kCGMouseEventClickState` encodes double/triple clicks [13].
- **Preflight:** `CGPreflightPostEventAccess()` / `CGRequestPostEventAccess()` check and
request the Accessibility-side permission for posting; without it events are dropped (silently, if you don't check)
[14].
- **Event taps:** `CGEvent.tapCreate` observes (and, with a default tap, can modify or
swallow) the input stream [12]. For Max this is for **takeover detection** (human grabbed the mouse/keyboard → pause)
and possibly a global kill-switch hotkey. Listen-only taps need Input Monitoring (or Accessibility); filtering taps
need Accessibility [14][15].

Costs/risks of coordinate input: it moves the real pointer, usually requires the target app frontmost, races with the
human using the same machine, and its success is unverifiable without re-observing. It is the universal fallback —
works on canvas, games, anything visible — and the least reliable primary mechanism. Prefer AX actions; use CGEvent
when there is no semantic path, and say so in the action log.

### 1.4 AppleScript, Shortcuts, App Intents

Three different "ask the app nicely" layers, in decreasing order of agent usefulness:

- **AppleScript / Apple Events:** scriptable apps (Finder, Mail, Notes, Calendar,
Music, Safari, …) expose a dictionary (SDEF) of objects and verbs — a data-model API, not UI automation. When it
exists it beats clicking: faster, background, verifiable. GUI scripting via `System Events` is a wrapper around the
Accessibility API and is strictly weaker than calling AX directly (subset of attributes/actions, silent no-ops instead
of `AXError` codes) [6]. Use AppleScript for app dictionaries; never for GUI scripting. Sending Apple Events needs the
Automation TCC grant per target app, `NSAppleEventsUsageDescription`, and (sandboxed) the
`com.apple.security.automation.apple-events` entitlement [16][17].
- **Shortcuts:** user-built automations connecting app actions; on macOS they can be run
from the `shortcuts` CLI. Useful as a user-extensibility surface ("Max, run my Morning shortcut") and as a way for the
owner to hand Max vetted workflows. Not a general agent substrate: Max cannot author arbitrary shortcuts at runtime
reliably.
- **App Intents:** the modern framework by which apps expose actions/entities to
Siri, Spotlight, Shortcuts, and Apple Intelligence [18][19]. Important in two ways: (a) Max itself should expose App
Intents so the owner can invoke Max from Spotlight/Siri/Shortcuts; (b) as more apps adopt intent schemas, some tasks
become callable actions instead of UI driving — but there is no general third-party API for Max to enumerate and
invoke arbitrary apps' intents today, so this is opportunistic, not architectural. (Unverified in detail; based on
Apple's WWDC material [18][19].)

Layering rule (converged on independently by Hunch [20] and others): **most direct layer first** — OS/API/files →
AppleScript dictionary → app-specific protocol (browser CDP etc., out of scope here) → AX tree → screenshot +
coordinates as gated last resort.

### 1.5 AX tree vs screenshot + coordinates

| Dimension | AX snapshot + ref actions | Screenshot + coordinates |
|---|---|---|
| Grounding | Exact: model picks an element id; OS actuates that element | Probabilistic: model estimates pixels; small/dense targets miss |
| Cost per step | Text, typically hundreds–low thousands of tokens after pruning | Image tokens every step; Anthropic-style loops recommend downscaling to ~1024×768–1280×800 to keep accuracy/cost sane [21] |
| Latency | IPC walk, tens–hundreds of ms if pruned; no image encode/upload | Capture + encode + vision inference each step |
| Background operation | Often yes (no focus/pointer steal) | Usually no (needs frontmost, moves pointer) |
| Verifiability | Re-read value/state of the same element | Re-screenshot and visually diff |
| Works on canvas/games/custom draw | No — empty tree | Yes, anything visible |
| Works on Electron/web views | Partial; shallow or DOM-shaped trees | Yes |
| Secure fields / system prompts | Values hidden; actions restricted | Visible as pixels, but input still blocked/restricted — and must be refused by policy |
| Failure mode | Missing/mislabelled elements, stale refs, hung target app | Mis-grounded clicks, coordinate-scaling bugs, occlusion |
| Privacy | Reads text content of fields (must redact) | Sees everything on screen incl. notifications (must crop) |

Hybrid is the answer, with AX as default: screenshot for orientation ("what app/dialog is this?"), for empty-tree
surfaces, and for verifying visual outcomes; AX for acting. Set-of-marks (screenshot with numbered element boxes from
the AX tree) is a good middle ground when the model needs spatial context but should still answer with an element id.
Coordinate-scaling mismatch (screenshot downscaled, click not scaled back) is a classic, documented failure of pure-
vision loops [21][22] — if Max ever clicks by coordinate, the helper (not the model) must own the transform.

---

## 2. Permissions, sandbox, distribution

### 2.1 The TCC grants Max needs

TCC (Transparency, Consent, and Control) gates protected resources per app identity; decisions live in TCC databases
and are managed in System Settings → Privacy & Security [23]. For Max's Mac helper:

| Grant | Why | How it is obtained | Notes |
|---|---|---|---|
| Accessibility | Read/operate other apps' UI; post synthetic events | No in-app grant possible; `AXIsProcessTrustedWithOptions(prompt:)` shows a system dialog pointing to System Settings, user flips the toggle manually [3][24] | The big one. Unscoped: cannot request "keyboard only" or "this app only" [25] |
| Screen Recording ("Screen & System Audio Recording" in recent macOS) | ScreenCaptureKit capture | Prompt on first capture attempt → System Settings toggle; restart of the app may be required [8][26] | macOS periodically re-confirms this grant (reported since Sequoia, kept in macOS 26) [24]; onboarding must handle re-prompts gracefully |
| Automation (Apple Events) | AppleScript dictionaries | Per-target-app prompt on first Apple Event to that app; needs `NSAppleEventsUsageDescription` [16][17] | One prompt per scripted app (Mail, Finder, …). Preflight with `AEDeterminePermissionToAutomateTarget` |
| Input Monitoring | Listen-only event tap (takeover detection, global hotkey) | Prompt / System Settings toggle [15][24] | Only if Max installs a tap. A filtering tap rides on Accessibility instead [14] |
| Full Disk Access | — | Manual toggle only | **Do not request.** Not needed for computer use; asking destroys trust and is a red flag in review/support contexts |

Grant UX rules:

- Explain before prompting, one grant at a time, in Max's own onboarding window, with a
deep link to the exact System Settings pane and a live status check (`AXIsProcessTrusted`,
`CGPreflightScreenCaptureAccess` / `CGRequestScreenCaptureAccess`, `IOHIDCheckAccess` for Input Monitoring).
- Never let a missing grant manifest as silent no-ops. Every tool result should carry
a structured `permission_missing` error naming the grant. Silent failure is the single most reported pain in this
space [14][26][27].
- Revocation is the user's, anytime, in System Settings; also `tccutil reset
<service> <bundle-id>` for support/debugging [27]. Max must detect mid-session revocation (check trust before action
batches) and stop cleanly, not retry-loop.
- Grants are tied to code signature identity. Ad-hoc-signed builds get a new identity
per rebuild: the toggle can show ON while the new binary is untrusted [27]. Sign every build — even internal ones —
with a stable identity from day one.

### 2.2 What the grants do not allow

Even fully granted, Max cannot (and must not try to): read secure-field values, click through system security prompts
(TCC dialogs, keychain prompts, Touch ID), operate at the login window / lock screen, or bypass SIP-protected
locations. Synthetic events targeting protected UI have been progressively blocked by Apple precisely because malware
abused them [28]. Design tasks to hand back to the human at these boundaries.

### 2.3 Responsible-process attribution and helper identity

TCC authorizes **identities**, not processes. A request is attributed to the *responsible process* — for a plain child
process, its parent [29]. Consequences:

- If the agent loop is a Python/Node process spawned by Terminal, Claude Desktop, or
Max's UI app, prompts name that parent and grants attach to it. The helper's own grant appears to "do nothing"
[29][30].
- A bare CLI binary has no bundle identity; AppleScript/TCC behaviour degrades unless
it embeds an Info.plist (`__TEXT/__info_plist`), declares usage strings, and is signed with entitlements [16]. Even
then, attribution fights are common.
- The robust pattern, used by cua-driver and others: ship a real `.app` bundle with a
stable bundle ID, install it in `/Applications`, launch it via LaunchServices (`open -g -n`) or as a login item /
LaunchAgent so it is its own responsible process, and have everything else talk to it over IPC [30][29]. TCC binds to
bundle ID + code-signing requirement; symlinked or relocated bundles break attribution [30].

This single fact decides the architecture more than any language preference does (Section 5).

### 2.4 App Sandbox, entitlements, hardened runtime

- **App Sandbox is incompatible with Max's core function.** Sending synthetic events
to other processes is disallowed in the sandbox; `CGEvent.post` silently does nothing, and no entitlement re-enables
it (the old temporary-exception entitlement is deprecated/not honoured). Workarounds via AppleScript `System Events`
exist for narrow text-output cases but are not a computer-use substrate [15]. Likewise, a sandboxed app cannot read
other apps' UI trees the way an Accessibility client needs to [25]. Conclusion: the Mac helper is **non-sandboxed**.
(The sandbox claim rests mainly on one detailed practitioner report [15] plus the App Sandbox design guidance it
quotes; it is consistent with how all projects in Section 3 ship, but flag it for a spike-test confirmation — see open
questions.)
- **Hardened runtime is required for notarization** and is compatible with everything
Max needs, provided entitlements are declared: Apple Events (`com.apple.security.automation.apple-events`) if
scripting, plus usage-description strings in Info.plist (`NSAppleEventsUsageDescription`,
`NSScreenCaptureUsageDescription`) [16][31]. Avoid `com.apple.security.get-task-allow` in distribution builds [31].
- Entitlements do not grant TCC permissions; they only make the app *eligible* to ask.
The user grant is always separate.

### 2.5 Distribution: Developer ID vs Mac App Store

- **Mac App Store:** requires App Sandbox → cannot do autonomous computer use as
designed. Additionally, App Review pushes back on requesting Accessibility when a less-privileged mechanism
(Automation) suffices [15], and remote-desktop-style functionality has its own guideline area (4.2.7 Remote Desktop
Clients) [32]. A sandboxed "Max Lite" (chat + Shortcuts + AppleScript-via-Automation) is conceivable later; it is not
the product described.
- **Developer ID + notarization (recommended):** sign with a Developer ID Application
certificate, hardened runtime, secure timestamp; submit to Apple's notary service (automated malware/signing scan,
explicitly *not* App Review); staple the ticket [31][33]. Gatekeeper then allows first launch with a normal
confirmation. This is how Hammerspoon, Peekaboo's app, OpenAB Computer, and similar tools ship [34][35][36].
- The iPhone remote app has no such constraints and can go through the App Store /
TestFlight normally; it never touches TCC on the Mac.
- Update mechanism (e.g. Sparkle) must preserve bundle ID + signing identity across
versions or TCC grants reset — test this explicitly.

---

## 3. Existing open-source projects to learn from

Verified via search on 2026-12-10. Star counts from secondary sources conflicted (e.g. Peekaboo 4.8k–5.6k, Cua 18k–35k
depending on source/date), so counts are omitted rather than guessed; "activity" is qualitative from the sources
cited.

| Project | Approach | Lang / license | Learn from it | Fragility / caveats |
|---|---|---|---|---|
| Peekaboo (openclaw) [35][37] | CLI + menu-bar app + MCP; screenshot + AX inspection, element ids, click/type/scroll/menu; signed DMG, permission onboarding | Swift, MIT | Closest reference for Max's helper: native Swift, permission UX, snapshot-id discipline, window-pinned interactions | Fast-moving; macOS 15+; MCP via Node launcher |
| Hunch (PrithviSeran/hunch-mcp) [20] | MCP server; layered: OS-API → AppleScript → web → AX snapshot/act by ref; screenshot+coords gated last resort that asks first | Python (PyObjC), license not verified in sources | The layering doctrine and "focus-free background" framing; playbook-as-server-instructions | Python process identity/TCC attribution (Section 2.3); small project |
| Cua (trycua/cua) [38][39] | Infrastructure: cua-driver (background desktop control, MCP/CLI), sandboxes, macOS VMs (Lume), benchmarks | Rust driver + Python/TS SDKs, MIT | Background delivery without stealing cursor/focus; `.app` in `/Applications` for TCC identity [30]; benchmark thinking | Large, fast-moving monorepo; cross-platform compromises; some macOS internals (SkyLight) per secondary sources — verify before copying |
| OpenAB Computer [36] | MCP daemon lending a Mac/Linux desktop to a remote agent; screenshot/mouse/key + AX `ui_snapshot`/`ui_action` by ref; Tailscale-aware auth; signed notarized pkg + permissions wizard | Swift, MIT | Remote-over-tailnet shape closest to Max's iPhone-remote model; Observe vs Owner profiles; grant/revoke model | Young (small repo per source); Linux AX deferred |
| Mira Computer Use (mirasim-ai) [40] | MCP; AX-tree text snapshots with numbered elements, scripted multi-step chains, one observation per chain; browser/Electron via extension/CDP | TypeScript, Apache-2.0 | "Chain steps, observe once" to cut model turns; text-first screen representation | Node identity for TCC; browser-centric |
| openJiuwen computer-use [41] | Engine + agent; AX tree + screenshots, MCP or Python SDK, macOS/Windows/Linux | Python, license not verified in sources | Receipts/verification of operations; cross-platform adapter structure | Heavyweight; development-snapshot warnings in README per source |
| opencode-computer-use [5] | MCP (TypeScript) exec'ing a single-file Swift helper (~600 lines): CGEvent, screencapture, AXUIElement | TypeScript + Swift, license not verified | Minimal viable helper; permission tool that opens Settings panes; notes on macOS 26 AX quirks | Screenshot-first; no daemon; identity = host process |
| macos-computer-use-mcp (npm) [11] | Swift core; Vision OCR `find_text`/`click_text`, background AX actions, live agent-cursor overlay, unsafe global input gated behind env flag | Swift, license not verified | OCR grounding with ambiguity refusal; overlay cursor; fail-closed defaults | npm packaging; verify provenance before trusting |
| Hammerspoon [34] | Lua bridge to macOS APIs: windows, hotkeys, events, AX-level UI automation | Objective-C/Lua, MIT | Decades of TCC/window-management scar tissue; daemon + menu-bar shape | Not an agent; Lua surface is not a model tool API |
| AXSwift (tmandry) [4] | Thin Swift wrapper over AX C API: `UIElement`, `Application`, `Observer` | Swift, license not verified in sources | Ergonomics; documented IPC-hang behaviour | Old/small; check maintenance before depending |
| AXorcist (openclaw) [42] | Swift AX wrapper + `axorc` CLI, JSON protocol, element matching, observation; macOS 14+ | Swift, license not verified in sources | JSON protocol for programmatic UI automation; Developer-ID-signed binary requirement noted | Young; tied to OpenClaw ecosystem |

Non-agent libraries worth evaluating: AXSwift/AXorcist (above) for AX ergonomics — or write a thin wrapper in-house,
since Max needs custom pruning/serialization anyway; Apple's Vision framework for OCR (Section 4.2);
ScreenCaptureKit/VideoToolbox directly rather than via wrappers. Rust bindings exist for
ScreenCaptureKit/CGEvent/VideoToolbox [43][14] if a Rust helper were chosen, but see Section 5.

What to steal, in order: Peekaboo's helper+onboarding shape; Hunch's layering and gated-coordinate-fallback; OpenAB's
tailnet auth + Observe/Owner profiles; Mira's chained-steps-one-observation; Cua's TCC-identity packaging discipline.
What not to copy: screenshot-first loops, Python/Node processes holding TCC grants, and any use of private APIs
(SkyLight etc.) without a fallback — private-API dependence is the main fragility in otherwise strong projects, and
Max is Apple-only by choice, not by necessity of hacks.

---

## 4. Seeing the screen cheaply; live view; safety

### 4.1 AX snapshot design

- **Scope:** snapshot one app/window at a time (frontmost, or the task's target app),
plus menu bar on demand. Never snapshot the whole desktop.
- **Prune:** drop layout-only containers with no role/title/action; collapse
single-child chains; cap depth and node count; truncate long text values with a marker; include only attributes the
model can act on (role, title/label, value, enabled, focused, frame, available actions). Keep frames — they enable
set-of-marks and coordinate fallback from the same snapshot.
- **Serialize** as indented text or compact JSON with short refs (`e12`). Text trees
are token-cheap and models handle them well; every project in Section 3 that publishes its format uses numbered
elements [20][36][40].
- **Refs:** helper-side map from ref → `AXUIElement` + a fingerprint (role, title,
frame, parent path). Refs are valid for one snapshot generation; before acting, re-validate the fingerprint and return
`stale_ref` (with a fresh snapshot) instead of clicking blindly. Do not promise cross-step stability the OS doesn't
provide; instead make re-snapshotting cheap and diffing explicit.
- **Diff:** return `changed: [...]` between snapshots (added/removed/value-changed)
so multi-step chains don't re-send the whole tree. Combined with chained actions (act, act, act, observe once [40]),
this is where the token/latency win compounds.
- **Wait primitives:** `wait_for_element(role/title, timeout)` and
`wait_for_value_change` built on AXObserver notifications, with polling fallback. Waiting semantically beats
screenshot-polling on cost and reliability [11].
- **Timeouts:** short `AXUIElementSetMessagingTimeout` per app; a hung target app must
produce a structured error, not hang the agent [4].

### 4.2 Screenshots, cropping, OCR

- Use `SCScreenshotManager` with a window/app content filter; downscale to a max long
edge the model handles well (~1280–1568 px class; own the resize, own the inverse transform) [10][21]. JPEG for
perception stills; PNG only when text crispness demands it.
- Crop to the relevant window/region (`sourceRect`) — cheaper, more legible, and
excludes notifications/other apps' content by construction.
- **OCR:** Vision `VNRecognizeTextRequest` (`.fast` vs `.accurate`,
`recognitionLanguages`, bounding boxes via `VNRecognizedTextObservation`) runs on-device and turns pixels into
clickable text refs without a vision-model call [44]. Use it for empty-tree surfaces: find text → bounding box → AX
hit-test at that point → act semantically if an element exists, else coordinate-click with the transform owned by the
helper. Refuse ambiguous matches (multiple identical labels) unless the model picks an occurrence [11].
- Cache: hash window frames; if unchanged since last observation, tell the model
"unchanged" instead of re-sending an image/tree.

Cost shape per step, qualitatively: pruned AX snapshot ≈ a few hundred to ~2k text tokens and no image; screenshot
step ≈ image tokens (order 1k+) plus vision latency, every step, with history bloat if images accumulate in context.
Prune old screenshots from context aggressively; keep AX diffs.

### 4.3 Live view to iPhone over Tailscale

- Pipeline: `SCStream` (display filter, excluding nothing the human shouldn't see —
the human sees what the agent sees, plus overlay) → `VTCompressionSession` H.264 with low-latency rate control
(`kVTVideoEncoderSpecification_EnableLowLatencyRateControl`: no frame reordering, one-in-one-out, hardware encoder;
Apple cites up to ~100 ms saved at 720p30) [45] → RTP/WebRTC-style or simple framed TCP/QUIC over the tailnet →
VideoToolbox decode on iPhone. HEVC is an option later; H.264 first for latency and compatibility.
- Parameters: start 1280×800-ish at 15–30 fps, adaptive bitrate (low single-digit
Mbps); the owner is watching an agent work, not gaming. Drop frames, never queue them; keyframe on demand (join,
resize, packet loss). Send cursor position and action events as a side channel so the iPhone can render a crisp
cursor/annotation layer over a softer video.
- Only stream while the iPhone is watching or a task is running; idle = no capture.
Screen Recording grant covers capture; the tailnet is the transport security, plus app-level auth (pairing) — do not
rely on tailnet membership alone (cf. OpenAB's allowlist + bearer model [36]).
- The model does not consume this stream. If a future model needs video, sample
stills from the same `SCStream` rather than running a second capture.

### 4.4 Overlay, takeover, kill switch, safety gates

- **Overlay on Mac:** transparent, click-through (`ignoresMouseEvents`), always-on-top
`NSWindow` per display drawing the agent cursor (distinct shape/colour), target highlight box, and a small "Max is
working — Pause" pill. Several projects ship a live agent cursor that glides to the target and fades when idle [11];
it is the single best trust feature. Exclude overlay from agent screenshots; include in live view.
- **Pause/takeover/kill:** global hotkey + menu-bar item + iPhone button, all hitting
the helper (not the model) so they work even if the agent loop is hung. Human input detected via event tap (or simply:
any real mouse/keyboard activity not synthesized by Max) auto-pauses foreground/coordinate actions. Kill = stop
actions, release modifiers/keys, leave apps as-is.
- **Confirm gates:** destructive or irreversible actions (delete, send, purchase,
overwrite, quit-with-unsaved, permission changes) require owner confirmation on Mac or iPhone, with a plain-language
description and the target element highlighted. Default-deny list: system Settings privacy panes, keychain/password
prompts, secure fields, payment UI — hand back to human.
- **App allowlist:** per-app policy (allow / ask / deny) enforced in the helper before
snapshot or action, not in the prompt. Banking, password managers, and Messages/Mail sending start as ask/deny until
the owner opts in.
- **Redaction:** secure-field values never leave the helper; snapshot text is
truncated; screenshots cropped to target window; action log stores what was done (app, element title, action) without
storing field contents by default.
- **Audit:** append-only local log of observations (hashes), actions, confirmations.
The owner can answer "what did Max do at 14:03?" without trusting the model.

---

## 5. Recommendation

### 5.1 Language and runtime for this layer

**Swift, native, in a dedicated helper app.** Reasons, in order of weight:

1. **TCC identity** (Section 2.3): a signed `.app` bundle launched via LaunchServices
is the only clean way to hold Accessibility + Screen Recording grants. Python (PyObjC) and Node bridges can call the
same APIs [20][40], but the grant attaches to the spawning host and breaks in exactly the ways support forums are full
of [29][30].
2. **API access:** AX (C API, fine from Swift), ScreenCaptureKit, VideoToolbox,
Vision, AppKit overlay windows, App Intents — all first-class in Swift, several awkward or wrapper-dependent
elsewhere.
3. **Signing/notarization/hardened runtime** are Xcode-native workflows [31][33];
a bundled Python/Node runtime complicates notarization and updates.
4. **Performance:** AX walking and frame handling are IPC/encode-bound; Swift removes
bridge overhead and GIL-style stalls. (Rust would also work technically [43][14], but loses AppKit/SwiftUI/App Intents
ergonomics for no Max-specific gain.)

The agent loop itself need not be Swift — but if Max's Mac app is native anyway (persona/memory files, menu bar,
onboarding), keeping the loop in the same app with a clean internal tool boundary is simpler than a second runtime.
Decide by where the model/tool plumbing is most productive; the helper boundary must exist either way so the loop can
be restarted/swapped without losing TCC identity.

### 5.2 Process architecture

```
iPhone app (remote: chat, live view, confirmations, kill switch)
        │  Tailscale (paired, authenticated)
Mac: Max.app (UI, menu bar, onboarding, persona/memory, agent loop, model clients)
        │  local IPC (XPC or Unix socket, typed tool protocol; MCP-compatible shape)
     MaxHelper.app (login item; own bundle ID; non-sandboxed, hardened, notarized)
        ├─ AX snapshot/act, CGEvent fallback, event tap (takeover)
        ├─ ScreenCaptureKit stills + live-view stream, Vision OCR
        ├─ AppleScript runner (Automation grants), Shortcuts runner
        └─ Overlay windows, safety policy enforcement, action log
```

- Helper owns policy enforcement (allowlist, confirm gates, redaction) so a
prompt-injected model cannot talk its way past it.
- UI app owns model credentials (Claude subscription / OpenCode Go) — the helper never
sees them and has no network egress except the live-view stream to the paired phone.
- Helper restarts independently; agent loop treats helper death as a tool error, not a
crash. Version the IPC protocol from day one.

### 5.3 Action API shape for the model

Small, semantic, ref-based; coordinates only as explicit fallback:

- `observe(app?, window?)` → pruned tree with refs + diff vs last observe
- `act(ref, action)` where action ∈ press / focus / set_value / select / show_menu /
increment / decrement; returns post-action diff or structured error
- `type(ref?, text)`, `key(combo)` — targeted typing preferred; global keystrokes
gated
- `scroll(ref, direction, amount)`, `wait_for(predicate, timeout)`
- `screenshot(window|region)` → image + transform metadata (helper-owned mapping)
- `click_at(x, y, in: screenshot_id)` — gated, logged, overlay-animated
- `apps()` / `launch_app` / `focus_app`, `applescript(app, script)` for dictionary
scripting, `run_shortcut(name)`
- Every result: `{ok | error{code, message, permission?}, observation_diff?}`.
Errors are branchable (`stale_ref`, `permission_missing`, `app_hung`, `policy_denied`, `needs_confirmation`), never
silent no-ops [6][14].

Expose the same surface as MCP tools if external agents should drive Max's hands; internally, typed IPC with the same
schemas.

### 5.4 Failure modes and mitigations

| Failure | Mitigation |
|---|---|
| Empty/mislabelled AX tree (canvas, Electron, SwiftUI quirks [5]) | Screenshot + OCR fallback; per-app playbooks; set-of-marks |
| Stale refs after UI change | Fingerprint re-validation, `stale_ref` + fresh snapshot |
| Target app hangs on AX IPC | Messaging timeout, per-app circuit breaker [4] |
| Coordinate scaling bugs | Helper owns transforms; clicks reference screenshot ids [21] |
| TCC grant missing/revoked/re-prompted | Structured errors, onboarding deep links, status UI [24][26] |
| Grant attached to wrong identity | `.app` helper in `/Applications`, LaunchServices launch [30] |
| Human and agent fight for pointer/focus | Background AX actions first; takeover detection; auto-pause |
| Destructive action by model error/injection | Helper-side policy, confirm gates, allowlist, audit log |
| Secure prompt / credential field reached | Hard stop, hand back to human; never type secrets |
| Live-view latency/bandwidth | Low-latency H.264, adaptive bitrate, frame dropping [45] |
| macOS update changes panes/APIs | Permission-status abstraction; don't hardcode pane names in logic; regression-test on betas |

### 5.5 Build order (MVP slice first)

1. **Spike (days):** Swift helper skeleton, stable signing identity, onboarding for
Accessibility + Screen Recording, `observe`/`act(press)` on 3 apps (Finder, Notes, Safari chrome), confirm sandbox
impossibility and attribution behaviour on the target macOS version. This de-risks Sections 2.3–2.4 empirically.
2. **MVP:** pruned snapshots + refs + diffs, set_value/type, wait_for, screenshot
fallback with helper-owned transforms, overlay cursor, pause/kill, action log, menu-bar UI. One model, one loop, tasks
on allowlisted apps only.
3. **Remote:** iPhone pairing over Tailscale, chat + confirmations, live view
(SCStream → VideoToolbox H.264), takeover from phone.
4. **Breadth:** AppleScript dictionary layer, Shortcuts runner, OCR grounding,
per-app playbooks, App Intents for Max itself, MCP exposure.
5. **Hardening:** notarized distribution + auto-update preserving identity,
permission re-prompt handling, beta-OS regression suite, benchmark tasks (fixed task set, success/cost/latency per
task — measure, don't vibe).

Explicitly out of MVP: Mac App Store build, coordinate-first vision loop, private APIs, Full Disk Access, credential
handling, multi-Mac support.

---

## Risks and open questions for the lead

1. **Sandbox claim** (Section 2.4) rests largely on one practitioner report plus
corroborating shipping behaviour. Spike-test `CGEvent.post` + AX reads from a sandboxed build on the target macOS
before finalizing distribution strategy.
2. **macOS 26/27 permission-pane changes:** search results contained unverified claims
about renamed Accessibility/Screen Recording panes and periodic re-confirmation [24][25]. Verify exact pane
names/flows on the owner's machine; design onboarding copy to be pane-name-agnostic.
3. **Background action reliability:** how often do `AXPress`/set-value work without
activating the app, per app category (AppKit, SwiftUI, Electron, Catalyst)? Needs an empirical matrix; it decides how
"invisible" Max can be while the owner works.
4. **Electron/web-view trees:** acceptable quality, or does Max route those apps to
browser-layer/CDP or screenshot+OCR by default? Overlaps muse2's browser research.
5. **Model choice for grounding:** AX-ref acting needs strong tool use, not vision;
screenshot fallback needs vision grounding. Do Claude-subscription and OpenCode Go models differ enough to route
observation modes per model?
6. **Live-view transport:** raw framed H.264 over TCP vs WebRTC (more machinery,
better congestion behaviour). Tailscale already encrypts; decide by latency tests.
7. **Helper/update identity:** confirm TCC grants survive Sparkle-style updates and
helper relocation; decide `/Applications` install requirement vs user-Applications.
8. **App Intents invocation of other apps:** is there a supported path emerging that
Max should design for, or is it expose-only for now? [18][19]
9. **License/provenance check** before borrowing code (not just ideas) from Section 3
projects; several licenses were not verified in the sources retrieved.

## Sources

1. AXUIElement — Apple Developer Documentation. https://developer.apple.com/documentation/applicationservices/axuielement
2. OS-Level Computer Use and Accessibility-Tree Semantic Grounding (2026). https://www.voxlang.org/architecture/os-agent-computer-use-and-accessibility-tree-research-2026/
3. How Mac apps add text suggestions to every app: the Accessibility API explained. https://dev.to/godnick/how-mac-apps-add-text-suggestions-to-every-app-the-accessibility-api-explained-1bfj
4. AXSwift core components / UIElement (DeepWiki). https://deepwiki.com/tmandry/AXSwift/3-core-components and https://deepwiki.com/tmandry/AXSwift/3.1-uielement
5. opencode-computer-use (Glama listing). https://glama.ai/mcp/servers/virajshoor/opencode-computer-use
6. AppleScript vs Accessibility API (macos-use.dev). https://macos-use.dev/alternative/applescript-vs-accessibility-api
7. ScreenCaptureKit — Apple Developer Documentation. https://developer.apple.com/documentation/screencapturekit
8. Capturing screen content in macOS (Apple sample, mirror). https://apple-docs.everest.mt/docs/screencapturekit/capturing-screen-content-in-macos/
9. SCStreamConfiguration — Apple Developer Documentation. https://developer.apple.com/documentation/screencapturekit/scstreamconfiguration
10. Mac Screenshot API: ScreenCaptureKit Swift Guide. https://www.itechguides.com/mac-screenshot-api-capture-a-window-app-or-display-with-screencapturekit/
11. macos-computer-use-mcp (Socket package page). https://socket.dev/npm/package/macos-computer-use-mcp
12. Quartz Event Services Reference. https://leopard-adc.pepas.com/documentation/Carbon/Reference/QuartzEventServicesRef/index.html
13. Platform Darwin input control (CGEvent synthesis notes). https://src.goframework.io/system-inputcontrol/raw/dev/platform_darwin.go
14. cgevents crate docs (permissions, preflight). https://docs.rs/cgevents/latest/cgevents/
15. Shipping Global Keyboard Shortcuts on macOS Sandbox. https://dev.to/quicopy/shipping-global-keyboard-shortcuts-on-macos-sandbox-the-part-apple-doesnt-document-57no
16. Making AppleScript Work in macOS CLI Tools (Steinberger). https://steipete.me/posts/2025/applescript-cli-macos-complete-guide
17. macOS Permissions & Privacy skill (Automation map). https://www.skillsdirectory.com/skills/aka-kika-macos-permissions-privacy
18. Get to know App Intents (WWDC25). https://developer.apple.com/videos/play/wwdc2025/244/
19. Develop for Shortcuts and Spotlight with App Intents (WWDC25). https://developer.apple.com/videos/play/wwdc2025/260/
20. Hunch MCP. https://github.com/PrithviSeran/hunch-mcp
21. How Claude Computer Use Clicks: Pixel Coordinates Explained. https://codezup.com/how-claude-computer-use-clicks-the-right-pixel/
22. Computer Use and Browser Agents (hybrid input, scaling). https://jatinbansal.com/ai-engineering/computer-use-agents/
23. TCC – macOS (overview). https://webiano.digital/knowledge-base/macos/macos-security-privacy/tcc/
24. Why a Mac app asks for accessibility permission. https://hop.tools/blog/why-mac-apps-ask-for-accessibility/
25. macOS Accessibility grant rename claim (unverified, low authority). https://getbytecraft.com/posts/2294380d/
26. macOS screen recording permission guide. https://tenvoai.com/blog/macos-screen-recording-permission
27. Comment on ad-hoc signing / TCC identity / tccutil. https://dev.to/autenai/comment/3h5ff
28. macOS synthetic-click bypasses (Objective-See research summary). https://vorant.io/reports/7a21054c-8d49-5cc4-91dd-ab27c0fcc70e/macos-synthetic-click-bypasses-hit-apple-ui-security
29. The Curious Case of the Responsible Process (Qt). https://www.qt.io/blog/the-curious-case-of-the-responsible-process
30. Notes on Enabling Hermes Agent Computer Use on macOS (TCC identity, /Applications). https://www.codenote.net/en/posts/hermes-computer-use-macos-setup-notes-2026/
31. Notarizing macOS software before distribution — Apple. https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution
32. App Review Guidelines (PDF). https://developer.apple.com/support/downloads/terms/app-review-guidelines/App-Review-Guidelines-English-UK.pdf
33. Developer ID — Apple Developer. https://developer.apple.com/developer-id/
34. Hammerspoon overview (MIT, Accessibility). https://hysenlabs.com/projects/hammerspoon-hammerspoon
35. Peekaboo MCP (Glama listing). https://glama.ai/mcp/servers/openclaw/Peekaboo
36. OpenAB Computer. https://github.com/openabdev/openab-computer
37. Peekaboo package page (Socket). https://socket.dev/npm/package/@steipete/peekaboo
38. Cua open-source infrastructure overview. https://dev.to/terminalchai/cua-open-source-computer-use-infrastructure-drivers-for-ai-agents-4len
39. trycua/cua review. https://andrew.ooo/posts/trycua-cua-open-source-computer-use-agents/
40. Mira Computer Use. https://github.com/mirasim-ai/computer-use
41. openJiuwen computer-use. https://github.com/openJiuwen-ai/computer-use
42. AXorcist (DocSearch index). https://docsearch.algolia.com/mcp/docs/repo/openclaw/axorcist
43. screencapturekit crate docs. https://docs.rs/crate/screencapturekit/10.0.3
44. VNRecognizeTextRequest — Apple Developer Documentation. https://developer.apple.com/documentation/vision/vnrecognizetextrequest
45. Explore low-latency video encoding with VideoToolbox (Apple WWDC, mirror). https://apple-docs.everest.mt/docs/wwdc/wwdc2021-10158/
