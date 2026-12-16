# Permissions: engine policy

**Status: engine policy and device proof built.** The engine stores the policy
(a revision, the eight category choices and the per-site Web rules), serves the
read/tighten API below, and enforces the stored policy in the approval gate: explicit Ask and Block apply in every
mode, Block beats Ask beats Allow across the applicable categories, an unreadable policy
fails closed for categorized tools, a mid-run change to Block expires pending cards in
that category, Memory Block/Ask reaches the background memory passes, and `desktop_act`
against Max or MaxAgent is hard-denied. The device API is API 3 (see
[Architecture](architecture/engine-api/versions.md), Versions).
Loosening needs a biometric device proof ([Device proof](device-proof.md)): a `PATCH` that
would loosen any mode without a valid proof answers 403 `needs_device_proof` and writes
nothing, while tightening needs no proof.

## What the owner controls

Existing chats and schedules keep their stored approval mode. New chats still default to
Full Auto and new schedules to Ask Risky. V1 does not add goal modes, form-submit rules,
or a policy audit log. “Always allow this site” is the one site rule (below).

Mac and iPhone show the same eight enforced rows. These IDs are the wire catalog, not
labels. Areas without a policy ID (files, messages, connectors) are not shown until they
have one. Each row shows its title, one line on what it covers, and its choice; one footer
under the rows says what Default means in each chat mode.

| ID | English / Turkish | Covered operations |
| --- | --- | --- |
| `web_browsing` | Web browsing / Web’de gezinme | All agent browser tools, including reading and navigation, `web_fetch`, which reads a page over plain HTTP (in a tainted conversation a fetch is Sending too, below), and `web_search`, Max's own web search (task 351); the provider's own search is never offered. The owner opening a browser is not an agent action. |
| `desktop_control` | Mac control / Mac’i kontrol etme | All `desktop_look`, `desktop_search` and `desktop_act` variants, and the Messages tools (`messages_read`, `messages_send`, `one_time_code`; task 611), and the Apple Mail tools (`mail_search`, `mail_read`, `mail_draft`; task 612), which control the Mail app. Until conversation taint (task 319) lands, every Mail call asks in every mode, Full Auto included, and so does a `desktop_look`, `desktop_search` or `desktop_act` on the Mail or Messages app; Allow cannot relax it below Ask, and a Block refuses it. A Block also stops the Mail reply sweep. The owner's native live view is separate. |
| `memory` | Memory / Hafıza | `memory_edit`, `memory_write` and `memory_append`, including SOUL.md writes and the background reflection and review passes. |
| `payment` | Payments / Ödemeler | A resolved payment commit or payment credential field. Merely viewing a checkout does not pay. |
| `send` | Sending / Gönderim | A `web_fetch` in a tainted conversation, whose whole address the called server reads; a resolved send or publish control or shortcut, or a Confirm, Submit or Sign in a form with a non-search field or in a messaging app or page; giving a page any file but a download going back to the origin it came from — a download given to another origin, or one whose origin is unknown, is a send and always asks, Full Auto included. `messages_send` asks in every mode while the chat is tainted (task 611; every chat until taint lands). Viewing and draft typing are not sending. |
| `delete` | Deleting / Silme işlemleri | A resolved destructive control or deletion shortcut, and `file_trash` (a move to the Trash, task 322). Editing text with Backspace is not deleting a file. In a tainted conversation it asks even under Allow and in Full Auto. |
| `system_settings` | System settings / Sistem ayarları | A resolved mutation in System Settings; also Return in a terminal, or Run or Cmd+R in a script app, which runs code; opening or reading a browser page on the owner's own network (loopback, private, link-local or tailnet addresses, `localhost` and `.local` names); an event or reminder Max adds to the Mac's own Calendar or Reminders through EventKit, which changes the owner's data outside any web page or app window (reading that calendar and those reminders is not gated; after the chat has read untrusted text such a write asks in every mode, Full Auto included); and a SOUL.md write, which changes standing behavior; it is Memory too, so a Block on either refuses it. A SOUL.md write asks in every mode, Full Auto included; Allow cannot relax it below Ask. |
| `run_commands` | Run commands / Komut çalıştırma | File writes, edits and undos outside the Max workspace ([Hands](architecture/hands.md), task 322), and the shell when it lands (task 321). Ask Risky asks; Full Auto allows unless the conversation is tainted, where it asks even under Allow. Deletes stay `delete` and network sends stay `send`. The API version stays 3 (task 514): the stable app does not mis-act on the new category value, so nothing old breaks. |

The choice labels are “Default” / “Varsayılan” (Inherit), “Allow” / “İzin ver,”
“Ask” / “Sor,” and “Block” / “Engelle.” Inherit uses the saved mode: Ask Risky
asks for Payment, Send, Delete, System settings and Run commands, while the other three inherit Allow.
Full Auto inherits Allow, but **explicit Ask and Block apply in every mode**. For several
applicable categories, Block beats Ask, which beats Allow. For example, allowing general
Mac control does not override an Ask on a recognized send button. Category IDs come from
the registry and the resolved action, not the model or the app. Block on Send or Delete
is **best effort** while Mac control is Allow: a custom control or shortcut may not be
recognizable. Mac control Block is the way to rule out agent desktop input;
unknown potentially committing actions must not be silently treated as safe.

In a tainted conversation (untrusted text has entered it; see [Hands](architecture/hands.md#taint-task-319)),
`memory_write`, `memory_append`, `goal_create`, `goal_update_progress` and `schedule_create` ask in every
mode, like a SOUL.md write: Allow cannot relax them below Ask, and Block still refuses. A `web_fetch` in a
tainted conversation asks in every mode too, classified as Sending beside Web browsing, because the server
it calls reads the whole address, path and query included, so an injected instruction could carry data out
in the query (task 358): an Allow on either category cannot relax it below Ask, and a Block on either
refuses it. Its card shows the host first and then the full address, the query in full (a long address
continues on the next rows), and its notification offers Open and Deny only, never Allow from the summary,
which names only the host. The taint that counts is the one from before the fetch: a clean conversation's
first fetch stays passive Web browsing as before, and taints the conversation for the next one. A tainted goal or
schedule write carries the Memory category for that check (only while tainted; untainted, those tools keep
no category of their own), so a Memory Block refuses it. Their card shows the full text that will be stored
(the goal title and progress note, the schedule prompt), so the owner sees what an injected page is trying
to save; a tainted write whose text does not fit the card whole (280 characters per field, one line with
single spaces, no hidden or control characters) is refused before any card, memory writes included; a
whole-file memory write is held to that line by line, its removed lines to the length only. Such
an approval can be allowed only where the whole text is shown: its notification offers Open and Deny only,
never Allow from the summary alone, and the approvals lists a notification opens show the card's detail
rows in full before their Allow.
Full Auto's Default therefore does
not allow everything in a chat that has read outside content; the permissions footnote in the apps says so.

Generic Mac input and browser extension removal also ask after taint, even when the normal
policy allows them. Observation remains available subject to the existing policy; a clean input
decision becomes unusable if the conversation reads outside content before dispatch. The Mac card
shows the resolved control and typed text, with known secrets removed and invisible characters
made visible in text; it cannot be allowed from a notification summary. If the text does not fit,
or a dialog's destination cannot be verified, the owner completes that step directly. Native Mac
input will not mutate protected startup documents in a tainted conversation. A recognizable
category Block still wins over this approval floor; for an arbitrary Mac control with unknown
effects, use Mac control Block to prohibit all agent input.
A tainted action assigned to System settings still asks, including opening a local-network page.
A browser site's custom action or shortcut may not expose its effect to the browser classifier.
Web browsing Block, or handling the action yourself, is the reliable boundary when the site
cannot be treated as read-only.

Memory Block means no memory writes at all: in-chat edits are refused and the
background reflection and review passes are skipped before dispatch; it does not
delete memory or the backups. Under Memory Ask, in-chat edits ask on a card and
the background passes are skipped and logged, since no card may appear without a
chat. Under taint, `memory_edit` asks in every mode. The owner's own
Memory/Soul editor is not an assistant tool. Existing password/security prompt bans
and OS grants remain. Hard-deny `desktop_act` whose target is Max or MaxAgent, by
bundle ID and by process ID, on the initial check and immediately before each native
input. Use the actual signed app bundle IDs from the build, not a window title. No
policy choice or approval overrides this restriction. Max merely being in front is not
a reason to refuse: the target app is brought forward for the input and Max is put
back in front after the batch.

### Source of memory evidence

An actual owner message can support a verbatim memory quote. Scheduled turns, signed-hook payloads
and generated idea prompts are not owner-authored even when their stored role is `user`. A follow-up
the owner types remains eligible. Hook chats are marked untrusted at creation; the upgrade also
marks older chats whose stored schedule turn carries the hook marker. Older rows lack a separate
hook type, so the upgrade uses the stored run link (or matching timestamp) as well as that marker.
A schedule prompt reproducing the exact marker can be marked conservatively.

**Proposed follow-ups (not enabled here).** Attaching a file authorizes Max to read it, not to treat
the file or its name as an instruction from the owner. Mark a chat when a filename or content becomes
model input, including a retained attachment from an old chat. Uploading or removing an unsent chip
alone does not mark the chat.

When accepted assistant changes to MEMORY.md are committed in an untrusted chat, preserve one
document-wide provenance marker before replacing the file. A later tool-capable run should read the
exact memory snapshot and its marker together; if it uses that memory, mark the receiving chat
before the model or any tool acts. Editing or tidying should not silently clear the marker. Unknown
provenance on a legacy document is not a trusted copy. This simple rule puts more actions behind
approval even when only one note reflects outside content; per-entry provenance and a reviewed
reset can be separate work.

### Memory and attachment provenance (task 633 proposal; not enabled)

Permission to read or save content is not proof that the owner wrote it. Approval
continues to permit the specific operation, but does not make the resulting content
trusted. Existing permission floors and Blocks still apply. The following is a
design for separate review before any runtime or storage change.

**Memory.** Start with one durable provenance marker for the active `MEMORY.md`,
not per-line attribution. A write derived from a tainted conversation marks the
whole document once there is a real change to commit. Recheck the conversation's
current taint at commit, after any approval wait. Persist the marker before the
atomic document replacement under the memory writer's synchronization, so a failed
or interrupted commit can leave a conservative marker but cannot leave new unmarked
text. If the marker cannot be saved, do not publish the text. Cover every assisted
write path, including appends and structured edits. Ordinary edits, consolidation,
and backup restores must not clear the marker. Define crash recovery and upgrade
behavior before landing: existing memory without reliable provenance is unknown,
not owner-authored by default. A fresh bundled template is different from an
existing document with unknown history.

Read the marker together with the exact memory snapshot under the same synchronization.
When a run will give that snapshot to a tool-capable model, mark the consuming
conversation before provider startup or any tool dispatch. Cover scheduled and hook
runs that read the same document; do not mark a run for memory it never receives.
If the snapshot and provenance cannot be read consistently, do not pass it off as
trusted. A document-level marker may ask for more approvals even when only one line
came from outside. Per-entry lineage and a deliberate, owner-reviewed way to establish
a clean document are separate designs, not automatic exceptions.

**Attachments.** Selecting a file authorizes Max to read it under existing rules; it
does not say who wrote its content or filename. Mark the conversation before the
model receives any attachment-derived text, pixels, filename or history stub, even
for a previously saved attachment, and before any tool-capable provider can act on
that context. Apply the same rule to every provider path that includes those inputs.
Staging an upload without exposing anything to the model does not mark the chat.
See [Composer attachments](composer-attachments.md) for the read and send boundaries.

Before enabling either rule, test an approved write followed by a separate read,
interrupted writes, unknown legacy state, tidy and restore, and attachment-only
history or provider-specific context. Assert that the mark is in effect before the
first affected tool decision and that owner consent does not erase it. Do not copy
attachment or memory contents into provenance records or diagnostic logs.

## Editing permissions

Use device-authenticated `GET /v1/policy` (no-store, strong ETag) and
`PATCH /v1/policy/categories/{id}` for one complete category choice. No replacement
PUT, since old clients omitting a category could otherwise clear Block to Inherit.
An unknown ID or choice returns 422. Require `If-Match` on changes (428 missing,
412 stale); change the revision in the same transaction. An explicit reset, if offered,
checks the same revision and counts as a loosening if it removes a restriction.
Device routes are never MCP tools; per-run, pending or revoked credentials do not
authorize inspection or edits.

Tightening is available on either paired device without a biometric step. For loosening
(Block to Ask/Allow, Ask to Allow, enabling Full Auto for an existing chat, or a schedule
change that reduces approval), require Touch ID or Face ID **on the device making the
change**. Compare effective choices for both modes when changing Inherit; if the effect
can loosen any mode, require confirmation. Do not silently use a passcode or the other
device when biometrics are absent, unenrolled, or cancelled.

Use LocalAuthentication with authenticated, device-bound proof, not a “biometric passed”
request flag: a nonexportable device signing key gated by current biometric
enrollment; enroll its public key only through the trusted owner pairing or local-owner
flow. Bind a short-lived, single-use daemon challenge to device, exact diff, revision,
and purpose; verify it and consume it atomically at commit. A device removal revokes
its proof key, enrollment changes invalidate local signing, and a replay, revision
race, no usable key or failed biometric check writes nothing. A paired bearer alone
never suffices to loosen policy.

## Approvals and running work

An effective Ask creates the same pending card in either mode, Full Auto included;
an effective Block refuses without asking. Decisions keep their run and verified
target, and are not tied to the UI's interpretation of the category. One card at
a time per run: a second overlapping Ask opens no card and is refused as already
waiting, never as an owner decision on a question the owner never saw; after a
denial or an expiry no new card opens in that run and the refusal names the
earlier card. A Block that lands between the gate's policy read and the card
opening leaves no pending card the owner could allow (task 424).

An approval record carries every applicable category: the approvals list
(`GET /v1/approvals`) and `approval_requested` events carry a nonempty `categories`
array with distinct IDs in stable catalog order, and the set is persisted with the
card. The single `category` stays filled with the most specific one for older
readers. Migration 13 rebuilds the approvals table and backfills each old category
as a one-element set, preserving IDs, status, timestamps and device decisions; old
stored events adapt on read to `[category]`, without rewriting the event log.
Unknown categories never allow execution.

At start, bind the stored mode and policy revision to the run. The decision for
an in-flight run can narrow but not broaden: compare the start rule against the
current one. `GateDecision.live` must check the policy revision as well as the
existing target/authority checks after waits and immediately before each action.
If a revision changes, reclassify the resolved target and check the new policy
before dispatch; never replay an action. A new Block expires pending cards in the
affected category, invalidates the run's scoped grants there, and wakes the waiter
without dispatch. Show the result as a localized event or Activity row:
“Blocked by permissions: Mac control” /
“İzinler tarafından engellendi: Mac kontrolü.” Keep raw tool errors out of that
user-facing path. Work already dispatched cannot be undone.

“Always allow this site” (task 246) is offered only for Web, never payments or SOUL:
the card's categories must be `web_browsing` alone, so a payment, send, delete,
system-settings or SOUL.md step on an allowed site still asks or blocks under its own
category, and a Web Block still refuses. Choosing it with Allow stores a per-site rule
in the permission policy (exact scheme and punycoded host; no wildcard, subdomain or
suffix match, no non-default port, IP literal, `localhost` or local-network name —
including `.lan`, `.home`, `.corp` and `.onion`, and a public name the page was
served from a local address for; only allowlisted Web tools are ever offered one,
never fills, uploads or extension loads). Hosts are UTS #46 non-transitional
IDNA, so `faß.de` and `fass.de` are different sites. It answers later Web Asks for
that scheme and host only. Storing or removing a rule bumps the policy revision in the
same transaction; removing is tightening, no proof needed. Creating a rule is a
loosening, exactly like loosening a category: it always needs a device proof, the
signed content binds the exact rule (`pending` to
`allowed+site_rule:{scheme}://{host}`), a plain-Allow signature never creates one,
and a keyless device cannot create one at all — there is no bearer path, the local
device included. The card option ships together with the Permissions list/remove
surface, so no rule the owner cannot see or remove can be created
(`always_allow_site` on `GET /v1/version` names the offer; the card's optional
`always_allow_site` field carries the exact `scheme://host`). Stored rules ride `GET /v1/policy` as the
additive optional `site_rules` list (`{scheme, host}`, API stays 3, empty when
absent), removed by `DELETE /v1/policy/site-rules/{scheme}/{host}` under the
category PATCH `If-Match` rule, answering the whole policy; unknown is 404
`unknown_site_rule`. An erase deletes the rules with the approvals.
Accepted v1 residual: navigation cannot know where a name will be served from before
loading it, so a ruled public name that later resolves locally (rebound or split-horizon
DNS) loads without a card. The next look or act is known to be served locally — a look
carries System settings — the rule never matches it, and it asks as its category asks.

Keep existing desktop batching when the effective result is Allow. When Mac control is
Ask, separate the steps at protected points so a changed target cannot inherit an old
decision. Offer “Allow for this run” / “Bu çalışma için izin ver” for the Mac control
category, bound to the current run and revision. It cannot grant Payment, Send,
Delete or System settings, or bypass a Block, revoked authority or target change.
Warn when a Block conflicts with desktop schedules (“This schedule needs Mac control” /
“Bu zamanlama için Mac kontrolü gerekiyor”), without editing or secretly unblocking them.

## System grants and rollout

`GET /v1/permissions` remains a read-only report of macOS grants, not engine policy.

Contacts is an optional MaxAgent grant. The contacts lookup tool takes a specific name and
one kind of address (phone or email); it does not read other fields or write contacts.
The lookup never requests Contacts permission; only the Mac grant rows ask (setup and
Settings → Permissions), through the local permission request route below. Without
existing access, Max reports the missing grant; the row's click asks first, then opens
macOS Privacy & Security → Contacts when the grant was refused or is limited.
Limited access only exposes contacts macOS made
available to MaxAgent. Contacts lookup does not send messages.

This read uses the active-run gate and macOS grant without a new approval card in either
mode. It is exposed to Claude subscription runs, not to the current restricted OpenCode Go
runner. Its result uses the existing tool/provider handling; the Contacts adapter creates
no separate contact cache, store, or diagnostic log. Tool events and later-turn tool
records retain the lookup and its outcome, not the queried name or returned address.
The requested answer itself can still appear in the conversation. The result is framed as data, not
instructions. Max marks the conversation as having read outside content before the
lookup runs, so later memory, goal, and schedule writes still need approval.

On iPhone show each grant’s status only (the footer says grants change on the Mac); do
not show the always-empty Automation row from `desktop/permissions.py`, and never send
a permission request from the phone. The Mac names each Automation app (“Automation:
Safari”). In Mac setup and Settings → Permissions, clicking a grant that is not given
asks first through the Mac-listener-only `POST /v1/permissions/request`, so the prompt
or pane registration is MaxAgent’s: “Allow…” while macOS has not asked yet, “Open System
Settings” once refused. Calendar and Reminders ride feature `permission_request` (task
440); Accessibility, Screen Recording, Input Monitoring, Contacts and Automation need
`permission_request_all` (tasks 857, 870), and an engine that does not list the kind's
feature is sent nothing — the click opens the pane instead. Each kind calls the native
registration or prompt API; after the ask, the exact pane opens when a switch still
needs flipping there (the registration-only kinds, a refusal, or limited access), and
stays closed when the ask granted it. An Automation ask names its target with
`bundle_id`, defaulting to Messages. Full Disk Access has no prompt: its row keeps the
one-click Finder reveal of MaxAgent beside the pane link and sends no request. The Mac
microphone row is the app's own grant, read and asked locally, never through the engine.
A native failure logs only the NSError domain and code, never its message or user info.
When Mac control is Allow but
Accessibility is missing, show “Accessibility is off on your Mac” /
“Mac’inde Erişilebilirlik kapalı” on that row. Permissions, scope actions, and
device-proof failure must be readable in English and Turkish on both surfaces.

1. **Release N, API 2 (no policy active):** the engine refuses a newer SQLite
   `user_version` rather than running past it. iPhone gates before history and
   approvals, as Mac does; `IOSRootView` must retain and honor `serverInfo`.
   Both REST and SSE readers accept a structurally valid but unknown category
   using a neutral “Approval needed” / “Onay gerekiyor” card with the original ID,
   never an automatic allow; Deny remains available. Skip unknown event types
   while advancing the SSE resume cursor, but keep reporting malformed known
   events. No new categories are emitted in this release.
2. **Release N+1, API 3:** activate policy and the new array contract together.
   Protected device API requests without the matching version header receive
   426; version discovery remains reachable, and local run-token tools keep their
   separate trust boundary. Older builds must not start automation on a policy
   store. The signed install/rollback path must refuse a pre-policy daemon or
   leave automation explicitly stopped; a client update banner alone cannot
   enforce Block on an older engine. Ship the architecture contract with the
   implementation; this draft records the owner's choice without claiming Ask
   already applies in Full Auto.

Store an additive policy revision and the seven validated overrides. Existing
modes are not rewritten. Corrupt policy or a newer schema fails closed for
affected tools, never silently restores Allow. Recovery must be deliberate on
the Mac; keep accounts, OS grants, saved modes and history unchanged.

## Erase

An erase started from the iPhone leaves three things on the Mac until the Mac app
catches up: the Mac window's live chat still shows the erased transcript, the chat
cache (`~/Library/Caches/Max/chat-cache.json`) keeps its copy, and the Spotlight
entries for the erased chats stay. The Mac clears its live chat and cache itself only
when the erase is started on the Mac; Spotlight is cleared only when the window
reconnects and reloads the chat list. [Privacy](privacy.md) lists everything an erase
removes and keeps.

## Acceptance

- Exercise real LocalMcp requests on an isolated store. Block a desktop action and
  verify no step is applied; block browser navigation with a local fixture server;
  block Memory and verify MEMORY.md is unchanged, including the background passes. Test
  overlapping effects, explicit Block and Ask in Full Auto, and a mid-run Block
  that expires the card and refuses the next step. Use one opt-in native
  `-m live` blocked-call test under the lead, not a real external write.
- Exercise Mac and iPhone end to end: tighten without biometric proof, loosen with
  proof, cancel, unenrolled device, revoked device, replay, timeout, stale ETag
  (412), two editors, restart and unreadable policy. Test scope expiry, no forged
  grants, native self-control refusal and a schedule that remains blocked.
- Use mixed-version REST/SSE fixtures on both listeners, unknown category Deny,
  skipped future event framing, old one-category records (migration preserves
  their decisions), absent API header 426, and a signed rollback that cannot
  bypass Block. Have the lead run native checks before activation.
