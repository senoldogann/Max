# Permissions: engine policy

**Status: engine policy and device proof built.** The engine stores the policy
(a revision and the eight category choices), serves the read/tighten API below, and
enforces the stored policy in the approval gate: explicit Ask and Block apply in every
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
Full Auto and new schedules to Ask Risky. V1 does not add goal modes, exact-origin site
rules, form-submit rules, “Always allow this site,” or a policy audit log.

Mac and iPhone show the same eight enforced rows. These IDs are the wire catalog, not
labels. Areas without a policy ID (files, messages, connectors) are not shown until they
have one. Each row shows its title, one line on what it covers, and its choice; one footer
under the rows says what Default means in each chat mode.

| ID | English / Turkish | Covered operations |
| --- | --- | --- |
| `web_browsing` | Web browsing / Web’de gezinme | All agent browser tools, including reading and navigation, `web_fetch`, which reads a page over plain HTTP, and `web_search`, Max's own web search (task 351); the provider's own search is never offered. The owner opening a browser is not an agent action. |
| `desktop_control` | Mac control / Mac’i kontrol etme | All `desktop_look`, `desktop_search` and `desktop_act` variants, and the Messages tools (`messages_read`, `messages_send`, `one_time_code`; task 611), and the Apple Mail tools (`mail_search`, `mail_read`, `mail_draft`; task 612), which control the Mail app. Until conversation taint (task 319) lands, every Mail call asks in every mode, Full Auto included, and so does a `desktop_look`, `desktop_search` or `desktop_act` on the Mail or Messages app; Allow cannot relax it below Ask, and a Block refuses it. A Block also stops the Mail reply sweep. The owner's native live view is separate. |
| `memory` | Memory / Hafıza | `memory_edit`, `memory_write` and `memory_append`, including SOUL.md writes and the background reflection and review passes. |
| `payment` | Payments / Ödemeler | A resolved payment commit or payment credential field. Merely viewing a checkout does not pay. |
| `send` | Sending / Gönderim | A resolved send or publish control or shortcut, or a Confirm, Submit or Sign in a form with a non-search field or in a messaging app or page; giving a page any file but a download going back to the origin it came from — a download given to another origin, or one whose origin is unknown, is a send and always asks, Full Auto included. `messages_send` asks in every mode while the chat is tainted (task 611; every chat until taint lands). Viewing and draft typing are not sending. |
| `delete` | Deleting / Silme işlemleri | A resolved destructive control or deletion shortcut. Editing text with Backspace is not deleting a file. |
| `system_settings` | System settings / Sistem ayarları | A resolved mutation in System Settings; also Return in a terminal, or Run or Cmd+R in a script app, which runs code; opening or reading a browser page on the owner's own network (loopback, private, link-local or tailnet addresses, `localhost` and `.local` names); and a SOUL.md write, which changes standing behavior; it is Memory too, so a Block on either refuses it. A SOUL.md write asks in every mode, Full Auto included; Allow cannot relax it below Ask. |
| `run_commands` | Run commands / Komut çalıştırma | Reserved for the shell and file writes outside the Max workspace ([Hands](architecture/hands.md), tasks 321 and 322); no tool resolves to it yet. Ask Risky asks; Full Auto allows unless the conversation is tainted, where it asks even under Allow. Deletes stay `delete` and network sends stay `send`. The API version stays 3 (task 514): the stable app does not mis-act on the new category value, so nothing old breaks. |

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
mode, like a SOUL.md write: Allow cannot relax them below Ask, and Block still refuses. A tainted goal or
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

Keep existing desktop batching when the effective result is Allow. When Mac control is
Ask, separate the steps at protected points so a changed target cannot inherit an old
decision. Offer “Allow for this run” / “Bu çalışma için izin ver” for the Mac control
category, bound to the current run and revision. It cannot grant Payment, Send,
Delete or System settings, or bypass a Block, revoked authority or target change.
Warn when a Block conflicts with desktop schedules (“This schedule needs Mac control” /
“Bu zamanlama için Mac kontrolü gerekiyor”), without editing or secretly unblocking them.

## System grants and rollout

`GET /v1/permissions` remains a read-only report of macOS grants, not engine policy.
On iPhone show each grant’s status only (the footer says grants change on the Mac); do
not show the always-empty Automation row from `desktop/permissions.py`. The Mac names
each Automation app (“Automation: Safari”) and offers System Settings only for a grant
that is not given. When Mac control is Allow but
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
