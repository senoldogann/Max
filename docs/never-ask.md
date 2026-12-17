# Never ask: design note (task 830)

**Owner decision (2026-12-16).** The owner chose a "Never ask" switch in
Settings. While it is on, Max asks nothing: every ask (category Ask,
Inherit resolving to Ask under Ask Risky, the taint-forced asks, the
always-ask paths and schedule asks) runs as Allow, with no card and no
Face ID. Block still blocks, and the hard refusals (protected apps, the
file tools' refused roots) stay. Turning it on needs one confirmation
with device proof; a small indicator shows while it is on. This
includes the asks the other architecture docs keep "in every mode":
saved-card payments, clipboard reads, uploads of a local file to a page,
login creation, extension loads, and IDENTITY.md and SOUL.md writes all
run without a card while the mode is on, even when the instruction may
have come from a prompt-injected page. The owner heard that risk, and
earlier rejected a payment floor in Full Auto for the same reason; it is
the owner's accepted risk, so no floor is kept under the mode. One rule
stays: the same action the owner denied earlier in a run, under an
unchanged policy, keeps refusing when it is checked again after Never
ask is turned on. This note makes no claim about a card that expired
unanswered, or about an equivalent action whose classification has
changed.

**Status:** built in task 830 (engine gate slice). The note below was
revised after the independent red-team review recorded at the end.
Base: `main` `de9483bf3`. The owner approved the mockup on cards
(2026-12-16, lead message 7503): one switch at the top of
Settings → Permissions, a one-time confirmation sheet when turning it on,
an instant off, a persistent indicator by the composer on iPhone and Mac
(a green dot since 2026-12-17, when the owner asked for the words to go;
"Never ask" / "Hiç sorma" stays its VoiceOver label and Mac help tag),
and Block stays blocked. While the mode is on, only the
Block choice stays editable; a Block row never dims. This note decides the
engine semantics before code, because this is the permission gate: a wrong
default here silently removes every approval card.

## The rule in one paragraph

Never ask is a policy-level mode stored on the `permission_policy` row and
read in the same snapshot as the category choices. While it is on, every
gate decision that would open an approval card resolves to Allow instead:
category Ask, Inherit resolving to Ask under Ask Risky, the taint-forced
asks, the always-ask paths and schedule Ask Risky all run without a card.
Block is a prohibition, not a question, and still refuses. Hard refusals
that are not questions stay refusals. Turning the mode off restores the
stored choices exactly as they were; the mode never rewrites them.

## What it overrides, and what it never touches

Overridden (Ask becomes Allow, no card, no Face ID):

- An explicit category Ask, and Inherit under Ask Risky
  (`store/policy.py` `effective_result`).
- The taint category asks (`_TAINT_ASKS`: run commands, system settings,
  delete) and the taint tool asks (`agent/taint.py` `_ASK_WHEN_TAINTED`:
  memory, goal and schedule writes, tainted `web_fetch`, generic desktop
  input, clipboard write, extension removal).
- The always-ask paths (`agent/tools/gate_categories.py` `always_asks`):
  IDENTITY.md and SOUL.md writes, giving a page a file the run did not
  download, a download given to another origin, first secret fill per host,
  `browser_create_login`, clipboard reads, the Mail and Messages tools
  (`_ASK_UNTIL_TAINT`) and desktop input aimed at Mail or Messages,
  `schedule_create` and `schedule_delete`, tainted calendar writes,
  `shell_run` osascript, extension install and persistence, and uploads.
- Schedule, hook, feed and idea runs keep their stored `ask_risky` mode;
  the gate override is what makes them not ask. The mode is not rewritten,
  so turning Never ask off restores their cards.

Never overridden:

- Any applicable category Block, including a corrupt stored choice
  (`invalid` resolves to Block). Block beats Never ask exactly as Block
  beats Ask today.
- An unreadable policy. It fails closed for categorized tools as today;
  Never ask is part of that row, so an unreadable row can never read as
  "on".
- Hard denials that are not questions: `desktop_act` against Max or
  MaxAgent, protected apps, the file tools' refused roots, and secrets
  never entering a prompt. A missing value only the owner has (a password
  Max does not hold) still stops the step and says so in chat; that is not
  an approval.
- The card-text limits exist only so a card can show the whole text, so
  while on they do not refuse: the pre-gate card-fit checks (tainted
  memory, goal and schedule writes, IDENTITY/SOUL and MEMORY.md writes,
  tainted file edits, tainted clipboard writes, upload names and paths,
  unshowable desktop targets) check the mode first and proceed under it,
  failing closed to today's refusal when the policy is unreadable. Input
  caps that are not card limits stay: the shell and AppleScript length
  caps are schema limits, not questions. `present_items` fetches under
  Never ask instead of refusing as it does under Ask.

The mode also scopes the questions that are not approval cards, or
"asks nothing" is false at the model layer. While on: `ask_owner`
clarifying questions do not open; the tool answers that Never ask is on
and the model proceeds on its best judgment, and the system prompt says
the mode is on (prompt-surface regeneration rides the gate slice).
`request_secret` and `request_owner_help` stay: a value only the owner
has, a login, a CAPTCHA and a payment step only the owner can do are
missing values and human-only steps, not approvals, and the
confirmation sheet words them that way. Skill proposals still wait for
owner review; they block no run. Needs-you keeps listing the questions
that remain.

## Where the override lives

One policy read per decision, not a flag threaded through callers.
`Policy` gains `never_ask: bool`, and `gate_result` in
`store/policy.py` takes it: Block and `invalid` return Block first;
only then does Never ask turn Ask into Allow. `effective_result` never
sees the mode, so loosening checks, `blocking_category`, the Mail guard
and the memory policy keep their stored-choice semantics. The
forced-ask boolean from `action_categories` is overridden in
`ApprovalGate._decide` from the same snapshot (`store/gate_state.py`
adds the column to its one SELECT), with the ordering fixed: Block
refuses first, then the mode allows (forced asks and
`refuses_instead_of_asking` included), and only then the site-rule and
run-grant branches, which the mode makes unreachable. `asks_for_risk`
today does its own separate `policy.read()`; it moves to the same
snapshot helper and returns False under the mode, so risky batches do
not split. No decision mixes a stale mode with fresh categories.

The live re-check (`agent/tools/gate_refusals.py` `live_check`) keeps its
shape: it already refuses when a Block lands mid-batch. The decision
basis is captured at check time (allowed only because of the mode, the
forced flag, the taint state) and threaded through `live`, the
clipboard wrapper and the owner-control wrapper, because "would now
ask" cannot be recomputed from categories alone. While the mode stays
on, the taint live refusals are suppressed with the rest. If the mode
has been turned off before dispatch, a step allowed only because of it
refuses; turning off must not let a queued batch finish under the old
permission. The refusal records no owner decision, like the taint live
refusal. Work already past its live check keeps running, and standing
effects created while on (a schedule, extension persistence, a SOUL.md
write) persist after off: off restores the questions, it is not an
undo, and the confirmation sheet says so.

Pending cards: turning Never ask on resolves every pending card as
allowed and wakes its waiter; a card left pending while the mode is on
would still be asking. The sweep alone is not enough: a gate check that
read the policy before the toggle can open its card after the sweep, so
`try_open` rechecks the mode inside its own transaction, mirroring
`policy_blocks`, and resolves allowed there with no push. A card whose
stored category set is unreadable expires instead of resolving. Mode
resolution never creates a site rule or a run grant. The store marks
the row with a new `never_ask` decided-credential kind (a table-rebuild
migration widens that CHECK, the wire enum and app decoding follow), so
Activity and the approvals list never show a phantom owner tap. The
toggle itself writes a structured log line and an Activity-visible
record naming the device, so "was it on, and who turned it on" stays
answerable.

Background passes follow the same rule through their existing policy
read: `memory_policy` (`memory/review_trigger.py`, wired in
`api/app.py`) returns allow under the mode unless Memory is Block, so
reflection and review run instead of skipping under Memory Ask; the
mode does not un-shadow reflection, which stays proposed rows until
its own task says otherwise. The Mail reply sweep is unchanged: Ask
never stopped it, Block and an unreadable policy still do
(`mail/guard.py`).

## Storage, wire and proof

- A keyed migration adds `never_ask INTEGER NOT NULL DEFAULT 0` with a
  `CHECK (never_ask IN (0, 1))` to `permission_policy`, named in the
  migration docstring as task 830. A stored value outside {0, 1} makes
  the row corrupt and fails closed, like a corrupt choice.
- `GET /v1/policy` gains the additive `never_ask: bool` with a default
  (API stays 3); a new app decoding an older engine's reply reads absent
  as false, as `site_rules` does, and older apps ignore the field. The
  per-category `effective` results keep reporting the stored choices
  without the override, so an older app shows the true stored policy and
  the new apps render the override themselves. `GET /v1/version` gains a
  `never_ask` feature flag so an app only offers the switch to an engine
  that has the route; the route joins MaxKit's `guarded-routes.json`
  contract gate in the same slice, and the upgrade smoke seeds and
  compares the new field. An older engine reading a store with the mode
  on ignores the column and resumes asking: the safe direction.
- `PATCH /v1/policy/never-ask` with a strict `{enabled: bool}` body
  (extra fields refused, a non-boolean refused) and the same strong
  `If-Match` revision rule as a category PATCH (428 missing, 412
  stale); the revision bumps in the same transaction. Repeating the
  current state is a no-op: no proof, no revision bump, the current
  policy returned. Device routes are never MCP tools; that stops a run
  flipping its own gate through the API, and no stronger claim is made:
  a cardless shell under the mode is the accepted Full Auto threat
  model.
- Turning it **on** is the largest loosening the policy has, so it takes
  the same device proof as any loosening: a single-use challenge signed
  over the exact diff (`policy:never_ask`, `off` to `on`, the revision,
  purpose `policy`; the canonical strings join `docs/device-proof.md`
  and MaxKit's signer in the same slice). The one-time confirmation
  sheet is the owner's reading step; the proof is what stops a stolen
  bearer from removing every card. This is the one place the mode adds
  a Face ID or Touch ID step, and a Mac with no biometric sensor cannot
  turn it on from that Mac: the switch there explains and routes to the
  iPhone instead of failing with `needs_device_proof`. The lead
  confirms this expectation with the owner before the engine slice,
  because the mockup promised one step. Turning it **off** is
  tightening: no proof, no confirmation, instant on either device.
- While on, category edits keep today's proof rules unchanged. Moving a
  category out of Block is a loosening and needs proof even though the
  mode currently overrides Ask; the stored choice is what returns when
  the mode goes off, so it must never be loosened silently under cover
  of the mode.
- Erase resets `never_ask` to 0 in the same in-place policy reset that
  returns categories to Inherit (`privacy/erase.py`), revision still
  only growing. An erased install never wakes up not asking.

## The taint reads decision

`_ASK_UNTIL_TAINT` (messages and mail reads, `messages_send`,
`one_time_code`, `mail_draft`) asks in every mode, clean chat or not;
its name predates taint landing. The lead's leaning was to narrow the
reads to the tainted-chat rule and keep send and draft gated. Decision
for task 830: **do not narrow in this task.** Never ask already answers
the owner's "asks nothing, nothing at all" for an owner who turns it
on, and narrowing changes the default for every owner who does not,
on a card count from production that nobody has measured yet. The
narrowing stays a separate task with that count in hand. Dissent is
recorded here so the lead can overrule it in review rather than
discover it in the diff.

## Visibility and audit

- The switch sits at the top of Permissions on iPhone and Mac
  (`PermissionPolicyScreen`, `PermissionsSettingsView`), above the eight
  rows. While on, Ask and Allow are locked, Block stays editable both
  ways, non-Block rows dim, and a Block row never dims (mockup fixed to
  match). The footer says Block still blocks and that turning the mode
  off restores the rows as shown.
- A persistent pill by the composer on both platforms while on, with an
  accessibility identifier, never text-only state. It is the one
  always-visible sign that cards are off; it must survive a chat switch
  and an app relaunch, reading the same policy the gate reads. Freshness
  across devices is a policy refetch when the chat appears and when
  the app becomes active, plus a throttled refetch from the
  connection watch's poll (every 15 s at most), so toggling on one
  device reaches the other's pill within that bound; a
  `policy_changed` live event would tighten it but is not built. A
  toggle on the same device moves the pill at once through shared
  indicator state keyed by policy revision, so a stale answer never
  overwrites a newer one (task 933). The pill is absent only on a
  verified off (or an engine known not to have the mode): unknown at
  launch, a failed read, or a verification older than 30 s shows a
  quiet checking dot instead (VoiceOver "Never ask: checking"), so a mode that may be on
  is never silent absence. An older app shows the
  stored rows with no pill and a false effective policy; that is the
  accepted mixed-version cost, and its category edits still work under
  the mode. The while-on row lock is presentation only: the engine
  still accepts a proof-carrying category edit, which is what keeps
  older apps and the proof flow working.
- Every action still lands in Activity through the existing tool-step
  records, and the step record carries that the mode allowed it, so
  Activity itself tells "the owner allowed this" from "the mode allowed
  this". The gate's diagnostic line gains the same resolution value;
  its closed verdict type and consumers change in the gate slice. No
  approval row is created for a step that never asked; the pending-card
  resolution above is the only mode-decided row.
- Strings in English and Turkish in the existing permission catalogs;
  UI tests assert on identifiers and state, never visible words.
- Release acceptance for the pill ordering (task 943), asserted on
  identifiers on iPhone and Mac: with the mode on, a fresh policy
  read shows `composer-never-ask-pill`; a foreground refresh
  replaying cached engine info that lists no `never_ask` (fetched
  before that read) leaves `composer-never-ask-pill` showing; only
  a newly authenticated engine version that still lists no
  `never_ask` removes it. A capability reading from cached engine
  info never overrides newer successful policy evidence within one
  pairing.

## Slices

Each slice at most 400 lines, one PR each, in this order:

1. This note, with the red-team review recorded below.
2. Engine store and wire: migration, `Policy.never_ask`, the
   decided-kind marker migration, wire field, PATCH route with proof,
   `policy_changed` event, erase reset, openapi and guarded-routes
   regeneration, upgrade-smoke field. The gate does not read the mode
   yet, so this lands with no behaviour change.
3. Engine gate: `gate_result` and forced override, `asks_for_risk`
   snapshot, live basis threading, `try_open` recheck and pending-card
   resolution, card-fit bypasses, background passes, model-layer scope
   and prompt, audit records; tests for every forced-ask path (allowed
   under the mode, Block still blocking, corrupt row still failing
   closed, off mid-batch refusing, on resolving pending cards, the
   toggle race opening no card).
4. Apps: switch, confirmation sheet, locked rows, composer pill,
   localization, UI tests on identifiers; iPhone and Mac in one PR,
   screenshots light and dark on both.

Task 729 runs while the red-team review of this note is pending, per
the lead's sequencing.

## Red-team review

Independent review against base `de9483bf3`, recorded 2026-12-16. The
core semantics held (Block first, stored choices untouched, proof to
turn on, instant off). Findings folded into the note above:

- A card could open after toggle-on through the `try_open` race and
  push; fixed by the in-transaction mode recheck, no site rule or run
  grant from mode resolution, unreadable category sets expiring.
- "One choke point" was overstated: forced asks, `asks_for_risk` (its
  own policy read), taint live refusals and the pre-gate card-fit
  refusals each needed their own rule; all now specified.
- Toggle-off needed the decision basis captured at check time, not
  recomputed; standing effects and already-running work are carved out
  of "off restores".
- "Asks nothing" was false at the model layer (`ask_owner`,
  `request_secret`, `request_owner_help`, skill proposals, the prompt);
  scoped explicitly above.
- Proof-on adds the mode's only Face ID step and cannot work from a
  Mac without a sensor; flagged for the lead to confirm with the owner,
  with the switch routing to the iPhone there.
- Pill freshness across devices, the older-app blind spot and the
  UI-only row lock are now stated instead of implied.
- Audit: toggle record with device, a real `never_ask` decided kind
  instead of a phantom owner tap, mode marking on the Activity step
  record itself, not only the diagnostic line.
- Background-pass and schedule-mode mechanisms corrected to the code
  (`memory_policy` in `review_trigger.py`; hook and feed modes are
  forced, not stored); `effective_result` pinned mode-free; wire
  decode direction, guarded routes and upgrade smoke added; the engine
  work split into two slices so each stays within 400 lines.
- Block and fail-closed claims keep their existing qualifiers: tools
  with no category and no forced ask run without a policy snapshot,
  today and under the mode.

Dissent kept: the taint-reads narrowing stays out of this task (see
above), against the lead's leaning, for want of a production card
count.
