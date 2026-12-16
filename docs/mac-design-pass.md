# Mac app design pass, screen by screen (Task 536)

Owner-review pass against `docs/mac-design.md` (steps 1–10) and `docs/design.md`.
Source measured at `cb05a118`; spot-checked against `origin/main` `c041110a` (see
Unverified). This doc proposes tasks; it changes no code.

## Evidence and its limits (read first)

- **No screenshots were obtained.** `gh` on the measuring machine was not
  authenticated, so the `mac-screen-tour` CI artifact could not be downloaded.
  Every finding is **source-only**: metrics, tokens and view structure from the
  SwiftUI source, not rendered pixels. Anything only a screenshot can settle
  (optical spacing, dark-mode fill contrast, avatar framing, shadow weight) is
  marked *(needs screenshot)*.
- The machinery exists: `apps/uitests/mac/MaxMacTourUITests.swift` captures 17
  pages (onboarding, chat-history, chats-panel, approval-card, the four
  inspector segments, activity, feed, ideas, goals, schedules, three settings
  panes, menu-bar), light+dark, English+Turkish, via
  `apps/scripts/mac-screen-tour.sh` as the `mac-screen-tour` artifact; plus an
  empty-chat mascot capture. In CI the tour step is `continue-on-error`
  (advisory, 14-day retention), so "the screenshot is the acceptance" is not
  enforced; only 2 of 17 Mac UI test files capture screenshots.
- **No tour stop at all**: pairing sheet/prompt, install progress,
  starting/not-running/needs-update, empty chat (except mascot), Settings panes
  other than Devices/Permissions/Appearance, Quick Ask, live viewer, document
  and editor sheets, report window, notifications. Those sections are least
  verified.
- `docs/mac-tour-findings.md` and `docs/mac-parity.md` are stale (measured at
  `16e0ae86`, still describing the deleted 32 pt-row sidebar). Do not review
  against them until re-measured.

## Summary

The redesign is half landed, and the landed half is the visible half. Steps
1–4 (tokens+frame, chat dress, chat list panel, inspector) are on main and
conform closely: 84 pt rail, floating pills, 720 pt chat column, 64 pt
composer pill, hover actions, 420 pt inspector, all to the doc's numbers.
Steps 5–9 are not on main: content pages have no page frame, Settings is the
stock separate window, ⌘K opens the chat list instead of a palette, and
onboarding/offline/menu-bar wear the old grouped-form dress. Most of that is
now in flight (table below); what remains open is step 9 (onboarding card,
offline/retry dress, menu-bar restyle), step 10 (chat beside a page, gated on
owner review), and the smaller per-screen defects. Follow-ups assume the
in-flight PRs land as-is; dependencies say so.

| In flight | Branch | Covers |
|---|---|---|
| Task 266 / PR #601 | `feat/task-266-page-frame` | Step 5: `MacPageFrame`, `MacPageScreens`, `MaxRowHover`, Goals+Schedules inside it, `ReadableColumn` width parameter |
| Task 269 / PR #602 | `feat/task-269-command-palette` | Step 8: `MacCommandPalette` + MaxKit `CommandPalette` model, rail search rewired. Note: PR #602 is this task per the board; the separate icons work (task 602, `feat/task-602-mono-icons`) is a different change — do not conflate the numbers |
| Task 268 / PR #608 | `feat/task-268-settings-card` | Step 7: `MacSettingsCard`, Appearance dress, rail/root wiring, tour updated |
| Task 435 / PR #603 | `refactor/task-435-install-phases` | **Not visual**: one `EngineInstallPhase` enum; renames states the install UI reads — land before any onboarding dress task |
| Task 267 / PR #614 | `feat/task-267-feed-ideas-activity` (stacked on 266) | Step 6: Feed/Ideas/Activity in the page frame — no longer open; review against §4 |

Good news, verified by grep over `apps/mac` + MaxKit: no hardcoded colors, no
SF Symbols in the Mac target (Lucide only; three survive in shared MaxKit —
`chevron.right`/`checkmark` in chat cards, `arrow.clockwise` in Activity), no
ad-hoc font sizes, no emoji in chrome, no decorative gradients (only the
spec'd Soul/Memory card gradients and live-viewer scrims). `#FAFAFA` is the
spec'd `background` token. Monospace only where allowed (card meta, code) plus
the Skills/Quick Ask spots below. Pill buttons are the spec'd 28 pt Mac
capsules except where iPhone 44 pt capsules leak in, noted per screen.

Cross-cutting weak points:

1. **Two type systems in one window.** Chat is `macChatBody` 16 pt; list rows
   use iOS styles resolving small on Mac (`rowTitle`=.headline,
   `rowSubtitle`=.subheadline, `caption`=.footnote). Chat reads at reference
   size; Feed/Goals/Activity read as a shrunken phone list. `mac-design.md`
   planned only `macPageTitle` (34 pt, defined, zero call sites on main) and
   never decided a Mac row size — that decision is missing, not just unbuilt.
2. **`macPageTitle`/`macChatBody` are fixed `.system(size:)`** — no Dynamic
   Type scaling, contradicting both design docs.
3. **Contrast**: warning captions in `.destructive` (#E5484D on #FAFAFA,
   ≈3.9:1, fails 4.5:1) in Permissions rows, Schedules hold failure,
   `OwnerNotesSection`, install failure; `design.md` reserves
   `destructiveText` (#C8333A) for this. Goal `plus` glyph in `textTertiary`
   breaks "tertiary = placeholders/disabled only". Same family: inspector
   header status text in dot-token colors (`statusGreen` 2.93:1, `badgeYellow`
   1.86:1) — color belongs on the dot, text in primary/secondary, as the
   status pill already does; `link` on `assistantBubble` 3.96:1; offline
   composer placeholder in `textTertiary` (2.46:1).
4. **Hover is chat-only** on main; 266 adds `MaxRowHover` (radius 12,
   off-token — add a hover token) for Goals/Schedules, 267 should extend it.
   Rail buttons have no hover/pressed/focus treatment at all. Icon sizes drift
   with no tokens (rail 24, pills 16, segments 18, hover 16, card arrows 20,
   activity 22).

## 1. Window frame and icon rail — landed, conforms

84 pt rail, avatar capped 56 pt with 12 pt status dot / yellow approvals badge
only off-chat (one-place rule), destinations centered (Chat, Search, Feed,
Ideas, Goals, Activity, Schedules, divider, New chat), 24 pt Lucide glyphs,
44 pt `surfaceMuted` selection circle, tooltips + ⌘1–⌘6/⌘K/⌘N, Settings +
menu at foot, 1 pt hairline, no toolbar/title — step 1 point for point.
Weak points: search icon opens the chat list until 269 lands (documented
stopgap); rail foot menu is version + Stop everything only (no updater exists,
correctly absent, but it does almost nothing); Settings rail button has no
shortcut (`shortcut: nil`, ⌘, comes from the `Settings` scene — 268 must
re-home it; its branch does toggle with ⌘,, verify in review); avatar
`min(appearance, 56)` has no floor, so a small Appearance choice moves
dot/badge off alignment (floor at 44 in rail); inspector can be toggled while
engine not ready but renders only when ready (scrim over nothing / lone
separator — gate the toggle); no narrow-column rule below ~640 pt, pills may
collide *(needs screenshot)*. Proposal: none new; land 269, verify ⌘, in 268.

## 2. Chat, composer, chat list panel — landed, conforms

Centered 720 pt column, bubbles radius 18, 16/12 padding, `macChatBody`
16 pt/1.45, floating 64 pt composer pill, hover copy + ellipsis beside the
bubble (mirrored in right-click menu), "Chats" pill top-left, status pill
top-right (36 pt, dot + status, "Approval needed" in `link` + yellow dot,
Reconnect/Share in menu), chat list 340×440 pt popover (radius 24, 28 pt
search field, rename 1–120 chars, delete with confirmation, New chat pinned),
empty-chat mascot gone after first message. Steps 2–3 as written.
Weak points: **status pill text unbounded** (`lineLimit(1)`, no max width; a
long host/Turkish line pushes it toward the Chats pill — cap 320 pt, middle
truncate, stated once in MaxKit; iPhone caps at 240); **chat list height fixed
440 pt** even with two chats (fit content up to 440, min ~200); **rename
editor is stock** (`TextField` + bordered buttons — use 28 pt capsules +
`surfaceMuted` field); transcript top padding 16 pt vs pills occupying 12+36,
so first message can sit under pills (Mac top inset ≈60); hover actions have
no tooltips and can clip at narrow widths; composer multiline radius stays 32
(cap 24); question/suggested rows radius 24 (spec 12), dashed stroke,
`assistantBubble` fill on `assistantBubble` bubble — flat in dark; result
cards same-fill. One shared `ChatCardSurface` (fill `surface`, as
action/approval cards do). Suggested replies/composer `plus` correctly absent.
*(Needs screenshot: long transcript with cards — tour stop is one exchange.)*

## 3. Inspector — landed, mostly conforms

420 pt panel, pushes wide, overlays with 0.32 scrim below 900 pt, Esc/close-x,
header avatar + "Max" + connection line, icon segment bar (Activity, Approvals,
Live, Soul and Memory, ⌥⌘1–4, remembered), badge counts only off-screen cards,
status pill/rail dot stand down while open. Activity: schedules summary over
timeline. Approvals: ask-first switch, queue, history. Live: browser/desktop,
nothing starts until asked, 28 pt capsules, double-click expands. Soul/Memory:
shared `MemoryCardView` pair opening the document sheet.
Weak points: **Approvals is a stock `List`** while other segments are
hand-built scroll columns; pending approvals are list rows, not the spec'd
cards (card form exists only in chat — reuse MaxKit `ApprovalCard` at panel
width; Allow/Deny order+size differs across inspector/iOS/chat, three
treatments; ask-first switch stock-tinted, likely system blue). **Empty states
are bare lines** ("No approvals yet.") vs full `MaxStateView` on pages — small
shared variant (40 pt icon circle + one line) for all four segments. Header
(~250 pt with segment bar) consumes top third every time; at 480 pt min window
height the Live segment overflows with **no ScrollView** — wrap it. Live stacks
custom capsule over stock segmented `Picker` + unstyled Open button, no preview
placeholder; share one `MaxSegmentedCapsule`. Browser-teach controls render
here but are absent from `mac-design.md` (doc behind app). Activity segment
mixes three leading columns (20 pt glyph, 44 pt circle, 40 pt tile) and day
headers share `rowTitle` with rows — align 40 pt tile, `sectionHeader` days.
Memory cards 388×291 pt each ≈594 pt of gradient; cap height on Mac (16:9).

## 4. Content pages — step 5 in flight (266), step 6 in flight (267)

On main each destination is hosted raw: full-width, no frame/title row/menu,
self-framed in `readableColumn()` = 720 pt (chat width) although
`pageColumnWidth` 900 and `macPageTitle` 34 exist unused; titles `screenTitle`
26 pt. 266 fixes Goals/Schedules; 267 (stacked on 266) does Feed/Ideas/
Activity. Findings below are the review checklist for both, plus defects
neither claims. Cross-page: title top inset differs (Goals flush 0 vs 16
elsewhere — verify 266 absorbs it); leading text inset 68/68/72/52 pt per page
(Activity 44 pt circle vs Feed 40 tile is arbitrary; one 40+12 column);
Feed/Ideas draw `Divider()` after every row including last (iPhone skips last);
three refresh models on five pages (`.refreshable` pull-to-refresh, none, and
Activity's toolbar Refresh with SF Symbol `arrow.clockwise` — only SF Symbol
in Mac UI, reintroduces removed toolbar chrome; delete it, use frame
ellipsis/refresh, drop `.refreshable` on macOS); no hover/right-click except
Ideas Hide.
Per page: **Feed** — 40 pt tile radius 12, no "YOUR FEED PROMPT" card (no
prompt data in `FeedSession` — correctly absent, waits on engine), no post
layout (time+ellipsis right, image, heart/Discuss) yet; empty state gains
undocumented "Go to Schedules". Post-row for existing data only. **Ideas** —
subtitle line no sibling has; "New ideas" is a stock toolbar text button vs
iPhone 36 pt capsule + spinner; Hide right-click-only; missing refreshing
placeholder row and empty-state action (message says click, action `nil`);
Mac `MacRowTile` vs iOS `RowTile` duplicate — one parameterized MaxKit tile.
**Goals** — shared iPhone screen, content matches step 5; flush title, lone
empty-Tracking line, create list always expanded, 44 pt touch targets.
**Schedules** — plus-circle already spec'd; no dividers (weakest separation);
bespoke empty state (64/300) vs shared `MaxStateView` (56/320); editor sheet
is iPhone grouped card (52 pt rows, 44 pt chips) pinned 480×600, stock
Cancel/Save — verify 266 re-dresses, not just re-frames. **Activity** — shared
screen reused in inspector, so page and glance differ only in width (doc wants
full vs glance); title truncates 1 line where 2 fit (2 on page, 1 in
inspector).

## 5. Settings — step 7 in flight (268); check it against these

On main: separate `Settings` window 860×640, stock `NavigationSplitView` +
`List` sidebar, every pane `Form(.grouped)` — 0% of step 7; 268 builds the
modal card (max-940×700, ⌘, toggle, persisted selection). Doc problems: panes
exist neither doc lists (Privacy, Skills; Mac-only Engine, Quick ask, Claude,
Reports, Setup), so the card must place ~11 sections, not the 7 drawn; owner
should see the full list before it lands.
Per pane: **Devices** — empty state caption in card, "Pair an iPhone…" buried
in section footer (primary action in footnote position; make it a row,
centered empty state). **Permissions** — closest to step 7; grant rows inset
26 pt more than policy rows (16 icon + 10 gap vs none); warning contrast (§
Summary). **Appearance** — 308 pt preview column with phone-shaped preview
showing iPhone name pill Mac chat doesn't have (misleading; mock a 16:10 Mac
miniature: rail strip, bubbles, composer pill); mode is 52 pt iPhone checkmark
rows, swatches ≥56 pt (step 7: dots + 3-way sun/moon/monitor segmented —
verify 268). **Privacy/About** — stock `LabeledContent`; "Erase Max" plain
destructive, confirmation field unlabeled. **Claude/Engine/Quick ask/Reports**
— stock forms; Engine Save has default-action, Claude Save doesn't; lone-button
`Section` cards read as Form filler; footer styles mix `.caption` and plain
`Text`. **Skills — the outlier, most inconsistent pane**: iPhone dress on Mac
(`SettingsCard` radius 24 + 52 pt rows + chevron on un-tokenized background,
raw `.headline`/`.subheadline.monospaced()` bypassing MaxTheme, slug in
monospace as primary content, 44 pt capsules vs Mac 28 pt rule, plain
"No saved skills", duplicate navigation title, `.refreshable` in settings).
Fix independent of 268; do not let the card restyle legitimize it as-is.
`SettingsCatalog` shared order is good; keep.

## 6. Onboarding, install, pairing — step 9 open

Separate welcome window (min 520×480), grouped `Form`: header, owner-name,
Setup checklist (install status, agent, login-item, permission grants, power,
dictation), iPhone-access, stock "Not now"/"Done" (Done disabled until
Accessibility + Screen Recording, reason only in accessibility hint). Step 9
wants centered card ~640 pt radius 28 over dimmed window, avatar+name, grouped
rows, one filled pill — none exists, no avatar in onboarding. **Install
progress is a caption**: `ProgressView` form rows, failure as `destructive`
caption (breaks "error text is never `destructive`", can append raw backup
path); first launch reads as settings form with spinner. 435 unifies phases
underneath (adds `recoveryBlocked` copy, same dress); dress task follows it:
icon+title+status rows, `MaxInlineError` failure, phase sub-caption, visible
completion state (today row just disappears). Grant rows: three trailing
control kinds, insets vary (login-item text 26 pt left of neighbours) — one
shared `SetupRow` with reserved icon column, reused in Settings → Setup.
Footer: filled 28 pt pill + caption naming what's missing. Scope creep:
iPhone-access raw address/port fields and port trivia in first launch.
Welcome/Settings/menu-bar deliberately keep system accent, so stock buttons
are system-blue off-theme by decision — card dress should revisit it.
**Pairing sheet** (360 pt, QR 240 on light quiet-zone, countdown, stock
buttons; expired state: QR vanishes, layout jump, no placeholder; error: no
icon/retry) and **pairing prompt** (400 pt, words-only hierarchy, stock
buttons, 1 s arm delay unexplained, "Pair" not prominent) are security
moments with no icon — add `smartphone` in 40 pt `surfaceMuted` tile, 28 pt
capsules, Pair accent-primary, sheet on `surface` token *(needs screenshot)*.

## 7. Retry, offline, update — step 9 open, close already

Starting = spinner + caption; not-running/needs-update = shared `MaxStateView`
centered in detail column with "Try again" + spinner; offline chat keeps
cached transcript + composer, pill shows disconnected + Reconnect. Missing vs
doc: no avatar above state; action is 44 pt `surfaceMuted` capsule, not filled
accent pill. Owner decision: shared state view everywhere, or avatar treatment
where app is broken? Recommendation: sleeping-mascot avatar only on
not-running, `MaxStateView` elsewhere, via Mac variant parameter in MaxKit.
Add tour stops with fixture states (none exist).

## 8. Menu bar — step 9 open

280 pt panel: status line, agent warning + "Fix", install row, menu rows with
hover fill radius 6, destructive "Stop everything" with inline confirmation
(per spec), result caption; glyph + Dock badge follow state windowless.
Diffs: system `MenuBarExtra` material, not `surface` radius-16 card; rows
16 pt icons/24 pt height (spec 24 pt icons); **no pending-approvals row**
(spec: opens inspector Approvals; today only "needs you" words, no click
target); Stop is stock bordered button among borderless rows, visible-but-
disabled at 0 runs (dead control), and its confirm Stop is `.defaultAction` —
Return fires destructive stop in a just-opened panel; remove that. "Report a
Problem…" is in neither doc's contract. Proposal: approvals row (shield-check
+ "N approvals waiting"), 28 pt rows/18 pt icons, Stop as `destructiveText`
menu row with same inline question *(needs screenshot for material vs card)*.

## 9. Notifications — no spec exists; inventory

Approval notifications carry Allow/Deny (Deny destructive), deny-only category
for unknown categories, open and failed-run categories; click opens chat +
Approvals segment highlighted; copy from card presentation helpers. Neither
doc specifies title/body structure — that absence is the finding. Proposal:
short `design.md` section (title = approval question, body = source + summary
first line, Allow/Deny, no emoji, Turkish from card strings); assert
title/body/actions in unit tests (not screenshot-able). Gaps: identical
sound/urgency for run-finished vs expiring approval (no
`interruptionLevel = .timeSensitive`, no `threadIdentifier`, N approvals = N
banners); permission denied is silent forever (surface once in Settings →
Permissions); `pairing-asking` category never registered (delegate fallback).
Verify Dock badge and menu-bar counts cannot disagree *(needs runtime check)*.

## 10. Quick Ask and live viewer — built, undocumented in mac-design

Quick Ask: 560×168 floating panel, `background` fill, radius 16, header,
plain field in raw `.font(.body)` (13 pt Mac — smaller than the 16 pt composer
it feeds), stock Cancel/Ask, no avatar/identity, no hairline, single line
truncates with no counter, Return alone does nothing. In neither doc.
Proposal: `macChatBody` field, 28 pt capsules (Ask accent), radius 24,
`surface` + hairline, share dress with 269's also-560 pt palette (whose scrim
is 0.18 vs spec 0.32 — fix in review), document in `mac-design.md`.
Live viewer window: picture on black, name + close top, age + zoom bottom,
pinch/drag/double-tap; scrims are spec'd gradients. Mac gaps: no
`.hiddenTitleBar` so system "Live view" duplicates in-content title; sheet
dress on near-white vs iOS black full-screen (decide or document); empty
state plain `body` text; no ⌘+/⌘0 zoom *(needs screenshot)*. Step 10 (chat
beside live view) stays gated on owner review of steps 1–9.

## 11. Command palette — step 8 in flight (269)
On main rail search/⌘K open the chat list; 269 adds `MacCommandPalette` + MaxKit
model. Review: footer must say chats-only until local matches exist; no dead rows;
↑/↓/Return/Esc; recents icon+title+snippet+time; scrim opacity (§10).

## Follow-up tasks, ordered most visible first
Each is one PR (≤400 lines) with its Mac UI test and tour screenshot compared by
eye; adding a missing tour stop is part of the task. "Depends" = land after it.

1. **Land the in-flight frame work** (266 page frame, 267 step 6, 269 palette,
   268 settings card, 435 install phases). Review checks: Goals title not
   flush-top (266); Feed/Ideas/Activity §4 checklist, Activity toolbar/SF
   Symbol gone (267); palette footer honesty + scrim 0.32 (269); ⌘, opens
   Settings, full ~11-section list, Appearance segmented + Mac preview (268).
2. **Step 6 residuals after 267**: anything §4 left unclaimed (Feed post-row
   for existing data, Ideas shared button/refreshing row/empty action/visible
   Hide, Activity 2-line title + 40 pt circle, hover/right-click everywhere,
   shared row/tile components in MaxKit). Depends: 266, 267. Skip items 267
   already lands; scope from its review, do not duplicate it.
3. **Skills pane Mac dress**: grouped card/form like siblings, MaxTheme styles,
   slug non-mono `caption`, 28 pt capsules, `MaxStateView` empty, drop
   duplicate title + `.refreshable`. `SkillsSettingsView.swift` (+ detail).
   Independent; before/inside 268 follow-up, not after.
4. **Step 9a: onboarding card** (depends 435): centered ~640 pt radius-28 card
   + scrim, avatar+name header, shared `SetupRow`, install phases as
   icon+title+status rows with `MaxInlineError`, filled Continue pill +
   missing-requirements caption; Settings → Setup reuses rows in 268's card.
5. **Step 9b: menu-bar panel restyle + approvals row**: `surface` card,
   approvals row opening inspector segment, Stop as destructive menu row
   (no default-action), row/icon sizes per spec. `MaxMenuBar.swift`.
6. **Approvals inspector as cards**: scroll-column rebuild reusing MaxKit
   `ApprovalCard`/`PendingApprovalCard` with Mac density, unified Allow/Deny,
   small shared empty-state variant for all segments, Live `ScrollView` wrap.
7. **Connection screens: avatar not-running state + tour stops**: Mac
   `MaxStateView` variant (sleeping mascot), filled accent Retry, fixture tour
   stops for starting/not-running/needs-update + pairing sheet/prompt.
8. **Pairing surfaces dress**: device tile + hierarchy, 28 pt capsules,
   expired/error placeholders in `MacPairingSheet`/`PairingPromptPanel`,
   `surface` sheet background. Small, security-visible.
9. **Quick Ask dress + document it**: `macChatBody` field, 28 pt capsules,
   radius 24, `surface`+hairline; Quick Ask/live-viewer paragraphs in
   `mac-design.md`; live viewer title-bar/empty-state/zoom shortcuts.
10. **Contrast and token sweep**: `destructive`→`destructiveText` warning
    captions, inspector header text color, goal `plus` out of `textTertiary`,
    offline placeholder `textSecondary`, Permissions/Setup inset alignment,
    Settings footer unification, Claude Save default-action, icon-size +
    hover tokens, SF Symbols/`font(.caption)` out of shared MaxKit cards.
    Independent, mechanical.
11. **Chat-surface stock corners**: status pill 320 pt cap, chat-list height
    fits content, rename editor capsules/field, rail hover/focus + avatar
    floor, inspector toggle gating, transcript top inset, composer radius
    cap, shared `ChatCardSurface`. Independent.
12. **Mac type decision + Dynamic Type**: owner decides Mac row size, then
    `macPageTitle`/`macChatBody` scale and row size applies across
    pages/inspector. Depends: 266+267 so applied once in the frame. Only
    item needing an owner decision before code.
13. **Docs catch-up**: re-measure `mac-tour-findings.md`/`mac-parity.md`;
    fix `mac-design.md` header (steps built), Settings list, Live
    browser-teach, menu-bar polling line; resolve spec conflicts (assistant
    bubble token, inspector segment naming, rail foot, approval accent);
    notification copy rules in `design.md`; tour stops + CI enforcement for
    step-9 surfaces. No app code.
14. **Step 10: chat beside a page** (live view first). Gated on owner seeing
    steps 1–9; do not start from this note alone.

## What could not be verified
- Anything visual: no screenshots (gh unauthenticated; t3/owner can pull the
  `mac-screen-tour` artifact). Every *(needs screenshot)* is where source
  metrics could still render badly — dark fills, shadows, avatar framing,
  narrow-window collisions, 268 card proportions.
- Whether PRs #601/#602/#603/#608/#614 as pushed match their local branches;
  branches were read, not PR pages. PR #602 = task 269 per board; task 602
  icons is separate work — its PR number was not asserted here.
- Runtime behavior (badge counts, notifications, Dock badge): no Mac build launched.
- Spot-checked at `c041110a` and still true: `macPageTitle` fixed 34 pt with
  no view call sites; `arrow.clockwise`/`chevron.right`/`checkmark` SF Symbols
  in MaxKit; Skills raw `.headline`/monospace slug + duplicate title +
  `.refreshable`; Quick Ask `.font(.body)` + radius 16; Approvals inspector
  stock `List`; status pill `lineLimit(1)` with no max width.
