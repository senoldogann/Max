# Permissions: engine policy

**Status: proposed.** Task #129. On 2026-12-11 the owner approved the v1 scope below after
the independent security and tool/domain reviews both requested changes. This document
implements no policy. Implementation waits for #125 and the rollout prerequisites.

## What the owner controls

Existing chats and schedules keep their stored approval mode. New chats still default to
Full Auto and new schedules to Ask Risky. V1 does not add goal modes, exact-origin site
rules, form-submit rules, “Always allow this site,” or a policy audit log.

Mac and iPhone show the same seven enforced rows. These IDs are the wire catalog, not
labels. Files / Dosyalar, Messages / Mesajlar and Connectors / Bağlantılar show
“Coming soon” / “Yakında”; they are grey, not tappable, and have no editable policy ID.

| ID | English / Turkish | Covered operations |
| --- | --- | --- |
| `web_browsing` | Web browsing / Web’de gezinme | All agent browser tools, including reading and navigation. The owner opening a browser is not an agent action. |
| `desktop_control` | Mac control / Mac’i kontrol etme | All `desktop_look` and `desktop_act` variants. The owner's native live view is separate. |
| `memory` | Memory / Hafıza | `memory_write` and `memory_append`, including the bounded nightly consolidation's rewrite. |
| `payment` | Payment / Ödeme | A resolved payment commit or payment credential field. Merely viewing a checkout does not pay. |
| `send` | Send / Gönderme | A resolved send or publish control or shortcut. Viewing and draft typing are not sending. |
| `delete` | Delete / Silme | A resolved destructive control or deletion shortcut. Editing text with Backspace is not deleting a file. |
| `system_settings` | System settings / Sistem ayarları | A resolved mutation in System Settings; also a SOUL.md write, which changes standing behavior. |

The choice labels are “Default” / “Varsayılan” (Inherit), “Allow” / “İzin ver,”
“Ask” / “Sor,” and “Block” / “Engelle.” Inherit uses the saved mode: Ask Risky
asks for Payment, Send, Delete and System settings, while the other three inherit Allow.
Full Auto inherits Allow, but **explicit Ask and Block apply in every mode**. For several
applicable categories, Block beats Ask, which beats Allow. For example, allowing general
Mac control does not override an Ask on a recognized send button. Category IDs come from
the registry and the resolved action, not the model or the app. Block on Send or Delete
is **best effort** while Mac control is Allow: a custom control or shortcut may not be
recognizable. Mac control Block is the way to rule out agent desktop input;
unknown potentially committing actions must not be silently treated as safe.

Memory Block also skips a nightly consolidation before dispatch and supersedes any
in-flight tidy write whose commit was not yet authorized; it does not delete memory
or the backups. Memory Ask is honored through the same broker before a rewrite,
including a nightly rewrite; if nobody answers, no rewrite occurs. The owner's own
Memory/Soul editor is not an assistant tool. Existing password/security prompt bans
and OS grants remain. Hard-deny `desktop_act` against the effective foreground Max
and MaxAgent bundle IDs, on the initial check and immediately before each native
input. Use the actual signed app bundle IDs from the build, not a window title. No
policy choice or approval overrides this restriction.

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
request flag. Proposed: a nonexportable device signing key gated by current biometric
enrollment; enroll its public key only through the trusted owner pairing or local-owner
flow. Bind a short-lived, single-use daemon challenge to device, exact diff, revision,
and purpose; verify it and consume it atomically at commit. A device removal revokes
its proof key, enrollment changes invalidate local signing, and a replay, revision
race, no usable key or failed biometric check writes nothing. Security review must
validate platform key handling and the trusted enrollment assumptions before code ships;
a paired bearer alone must never suffice to loosen policy.

## Later: connector policy

The [Connectors proposal](connectors.md) is not part of the seven-row launch. When the
owner approves that later release, the trusted policy registry adds stable IDs such as
`connector.google_calendar.read` in the same store and revision, with the same
conditional category PATCH and biometric proof. Inherit means Ask for connector reads
in both modes. API 3, the complete registry and a compatible client are prerequisites;
an incomplete or inactive registry never registers connector tools. No separate policy
endpoint or alternate grant overrides Block.

Before a connector returns external data to a run, the run authority records that fact.
This is monotonic for the run, not an owner-editable setting. Browser navigation and
outbound effects, desktop actions and eligible memory writes then require Ask in either
mode, even with an Allow on their general category. Block still wins. The dispatch check
uses both current policy revision and the run's external-data flag; an earlier allowance
does not apply after the flag changes. Approvals use trusted action and destination
metadata, not provider text. Automatic memory, Ideas, schedules and helper runs must
not receive an unmarked copy; the pilot does not export connector results to those inputs.

## Approvals and running work

The current `ApprovalStore.open` in `store/approvals.py` requires
`approval_mode='ask_risky'`; the gate in `agent/tools/gate.py` returns early for
Full Auto. Change both, so an effective Ask can create the same pending card in
either mode. Decisions keep their run and verified target, and are not tied to
the UI's interpretation of the category.

Wire responses and `approval_requested` events carry a nonempty `categories`
array with distinct IDs in stable catalog order, not a chosen primary category.
Persist the set with the card; the existing `approvals.category` CHECK in
`store/db.py` requires an approval table rebuild. Backfill each old category as a
one-element set, preserving IDs, status, timestamps and device decisions; adapt
old stored events on read, without rewriting the event log. Unknown categories
never allow execution.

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
On iPhone show “Fix on your Mac” / “Mac’inde düzelt”; do not show the always-empty
Automation row from `desktop/permissions.py`. When Mac control is Allow but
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

## Acceptance

- Exercise real LocalMcp requests on an isolated store. Block a desktop action and
  verify no step is applied; block browser navigation with a local fixture server;
  block Memory and verify MEMORY.md is unchanged, including nightly tidy. Test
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
