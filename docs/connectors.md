# Connectors: a small, owner-approved catalog

**Status: proposed, awaiting owner design review.** Task #131, taken over from draft PR #155
and rebased onto current `main`; revised after OAuth and tool-policy review. No behavior changes.
[Permissions](permissions.md) does not show a Connectors area yet: areas without a policy ID are
not shown until they have one, so this note also proposes the connector policy IDs. The device
API is API 3 on `main` now. Implementation stays paused until stabilization ends, the owner
approves scope and the first connectors (open questions at the end), and independent reviewers
clear the release gates below.

## Catalog and pilot

A connector is a known account, with a small set of tools and a revocable grant. Mac and iPhone
share **Available** and **Connected** tabs, search, Featured and category sections, shipped
brand icons and a one-line description. Connected shows the daemon's actual state. Both UIs use
English and Turkish for Connect / Bağla, Finish on your Mac / Mac’inde tamamla, Connected / Bağlı,
Reconnect / Yeniden bağla, Disconnect / Bağlantıyı kes, and Temporarily unavailable /
Geçici olarak kullanılamıyor. Show the data, permission and retention summary before consent.

Roll out the read-only catalog in the order below. Scope names use the common prefix
`https://www.googleapis.com/auth/`. Do not request scopes for later stages during the first consent.

| Stage and service | Narrow grant and verification class | First operation and limits |
| --- | --- | --- |
| 1 · Google Calendar | [`calendar.events.owned.readonly`](https://developers.google.com/workspace/calendar/api/auth), sensitive: personal/internal exception or sensitive review. | List events on the owner's `primary` calendar with [Events:list](https://developers.google.com/workspace/calendar/api/v3/reference/events/list). No calendar directory, shared calendars or event writes. |
| 2 · Google Contacts | [`contacts.readonly`](https://developers.google.com/people/api/rest/v1/people/searchContacts), plan for sensitive review unless the personal/internal exception applies. | Search saved contacts; return the name and only the requested address or phone field. No Other Contacts, organization directory or bulk export. |
| 2 · Google Tasks | [`tasks.readonly`](https://developers.google.com/workspace/tasks/auth), plan for sensitive review unless the personal/internal exception applies. | List task lists and bounded open items from the chosen list. No completion or changes. |
| 3 · Google Drive | [`drive.file`](https://developers.google.com/workspace/drive/api/guides/api-specific-auth), non-sensitive: no sensitive/restricted review; basic app verification if applicable outside the exception. | Inspect metadata and read a file the owner explicitly picked; no all-Drive search or automatic traversal of folders or shortcuts. |
| 3 · Google Docs | `drive.file`, non-sensitive, same verification as Drive. [`documents.readonly`](https://developers.google.com/workspace/docs/api/auth) is sensitive and covers all Docs; do not request it. | Read a bounded excerpt from a picked document using [documents.get](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/get). No comments or edits. |
| 3 · Google Sheets | `drive.file`, non-sensitive, same verification as Drive. [`spreadsheets.readonly`](https://developers.google.com/workspace/sheets/api/scopes) is sensitive and covers all Sheets; do not request it. | Read a named, bounded cell range from a picked spreadsheet with [values.get](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/get). No edits. |
| 4 · Gmail | [`gmail.readonly`](https://developers.google.com/workspace/gmail/api/auth/scopes), restricted: personal/internal exception if applicable; otherwise restricted verification and any required annual security assessment. | Read the text of one owner-selected thread. No attachments, HTML, broad mailbox scan or background indexing. `gmail.metadata` is also restricted and cannot read bodies. |

The public People and Tasks references list the scopes but do not label their sensitivity.
Treat both as sensitive for planning and confirm the exact labels in the owner's Google Auth
Platform Data Access screen before enabling them. Recheck all classifications in that screen.
For Calendar, do not call
[CalendarList:list](https://developers.google.com/workspace/calendar/api/v3/reference/calendarList/list)
with the Events token; that would be a different grant.

`drive.file` limits *which files*, not which operations. OAuth can permit write access to
picked files, but Max dispatches only approved read methods and discloses the difference.
A URL or file ID pasted into chat is not evidence that the file was picked. The
[standard Google Picker for the web](https://developers.google.com/workspace/drive/picker/guides/web-picker)
uses an access token in browser JavaScript and a configured origin. Release stage 3 only after a
separate file-selection review proves a Google-supported, owner-operated flow that cannot expose
a general connector credential to agent-controlled JavaScript or the normal browsing profile.
Until that review clears, keep the flow unavailable; do not replace it with an all-files grant.
Any further Google service needs the same scope, data destination and first-operation review.

A local, typed adapter is the smaller first pilot: allowlisted provider endpoint, bounded
result, stable policy ID, no runtime tool discovery. The tradeoff is maintaining the API
mapping. [Google documents first-party Workspace MCP endpoints and personal desktop clients](https://developers.google.com/workspace/guides/configure-mcp-servers).
A later approved experiment may compare the same one Calendar read with setup clicks, p50/p95
latency, scope behavior, cancellation and auth errors. Any remote transport runs inside maxd;
never configure it directly in an underlying model CLI or give that CLI a connector secret.
Pin HTTPS host, OAuth issuer and resource, grant, and allowed tool schemas; require the
[MCP authorization boundary](https://modelcontextprotocol.io/specification/latest/basic/authorization).
Reject unexpected redirects, tokens intended for another resource and unknown tools. Never use
provider read-only hints as authority, forward an existing Max/provider token, or bypass a
provider-side confirmation. No arbitrary custom servers in scope.

## Google read tools (task 373)

The stage 2 and 3 read tools are local typed adapters over allowlisted Google endpoints;
a model-supplied ID or URL is never evidence that the owner picked a file. Each result is
a fixed-field bounded projection with markup and control characters stripped.

| Service | Tool | Operation and limit |
| --- | --- | --- |
| Contacts | `google_contacts_search` | `people.searchContacts` with the query and exactly one requested field (`email` or `phone`); name plus that field only, at most 10 results; no Other Contacts, directory or bulk export. |
| Tasks | `google_tasks_lists` | List the owner's task lists, titles only. |
| Tasks | `google_tasks_open` | Open items from one chosen list, at most 50, title and due date only; no completion or changes. |
| Drive | `google_drive_file_metadata` | `files.get` metadata for one picked file: name, MIME type, modified time and size; no listing or download. |
| Docs | `google_docs_excerpt` | `documents.get` for one picked document, plain-text excerpt capped at 8,000 characters; no comments, structure or edits. |
| Sheets | `google_sheets_range` | `spreadsheets.values.get` for one picked spreadsheet and a named range capped at 200 cells; no edits. |

These tools register and dispatch on the **Claude subscription** provider only; Claude API
and OpenCode Go get a clear refusal, with no fallback. OAuth consent, Keychain storage, the
one-shot callback listener and refresh follow [Project and consent](#project-and-consent) and
[Credentials, revocation and retained history](#credentials-revocation-and-retained-history);
refresh is serialized per grant and fenced by the grant generation.

All six read tools are **untrusted** rows in `agent/taint.py:TOOL_TRUST`:
`google_contacts_search`, `google_tasks_lists`, `google_tasks_open`,
`google_drive_file_metadata`, `google_docs_excerpt`, `google_sheets_range`; the
[cross-tool rule](#one-permissions-surface) applies to every result. Their policy IDs are
`connector.google_contacts.read`, `connector.google_tasks.read`,
`connector.google_drive.read`, `connector.google_docs.read` and
`connector.google_sheets.read`; they use the existing policy surface and no
connector-specific endpoint.

Future writes (`google_contacts_create`, `google_contacts_update`, `google_tasks_create`,
`google_tasks_complete`, `google_drive_upload`, `google_docs_append` and
`google_sheets_update`) stay unregistered until each has its own approved scope, separate
review and explicit category mapping. Sharing, outgoing mail and event creation map to
**Send**; trashing or removing data maps to **Delete**; both ask even in Full Auto. No other
mutation registers until mapped and covered.

## Project and consent

At implementation time, set up the **owner's own** Google Cloud project together
(working name `max-owner-connectors`; nothing is provisioned). Use a new
[Personal mode project](https://support.google.com/cloud/answer/15544987) for the owner's
single Google Account if available and suitable. It is not shareable or convertible to
External or Internal. A genuine organization-owned Internal app is an alternative only for
members of that Workspace or Cloud Identity organization, and administrator restrictions may
still apply. [Google's verification exceptions](https://support.google.com/cloud/answer/13464323)
cover eligible Personal and Internal use, not public distribution; they do not waive data-use
rules. If Personal mode is unavailable, confirm eligibility for any alternative before
enabling the affected service. Use a separate sandbox Testing project for fixtures.
[External Testing refresh tokens generally expire after seven days](https://developers.google.com/identity/protocols/oauth2);
weekly reconnect is not the personal release plan.

1. In Google Auth Platform, choose the owner account and eligible project audience. Enable only
   the APIs for the stage being released in the Google API Library.
2. Create a Desktop app OAuth client. Mark it for AI-agent use in
   [Clients](https://support.google.com/cloud/answer/15549257); do not reuse an ordinary
   interactive client. Review the exact stage scopes and classifications in Data Access and
   any Workspace admin restrictions. Do not enable domain-wide delegation.
3. Enter the project/client settings only on the owner's Mac. Put any supplied client secret
   directly into Keychain, not CLI arguments, environment variables, repo, chat or config.
   Show the exact account, data and model destination before granting scopes; validate against
   a test account before using the owner's data.

Before Gmail ships, document the permitted app type and confirm with independent review that
the actual grant and model transfer comply with Google's policies. Unless the intended use
qualifies for an exception, restricted verification is required. Google's
[restricted-scope rules](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)
and [Gmail scope guide](https://developers.google.com/workspace/gmail/api/auth/scopes) require
security assessment where restricted data is stored or transmitted through servers under the
verification program. Sending mail text to the subscription model is a server transfer, even
if the OAuth token never leaves the Mac. Do not assume the desktop architecture or a verification
exception alone makes this transfer permissible. If eligibility or compliant handling cannot be
demonstrated, leave Gmail unavailable.

A paired iPhone may request a short-lived connection, not start OAuth. Only an explicit
click in native Max.app on the Mac starts consent. Show the expected account, connector and
requested scopes, then open the system browser using the documented
[desktop flow](https://developers.google.com/identity/protocols/oauth2/native-app): PKCE S256,
one-use state bound to the connector and authorized device request, `prompt=consent`,
`login_hint` and `include_granted_scopes=false`. A login hint is not an identity check.
Verify the OAuth/identity response against the expected account, issuer, audience and nonce
as applicable; reject missing required scopes or unexpected extra scopes without storing a
grant. Never silently replace the account on reconnect or combine a grant with broader scopes.

For Google, use a separate, one-shot listener bound to **127.0.0.1** on an OS-assigned ephemeral
port, not `localhost`, not either served port, and never mounted in the main daemon router. No Tailnet
proxy route, web relay, embedded browser or paste-a-code flow. One callback request consumes
the attempt, valid or not; otherwise close after ten minutes, cancel, or device revocation.
Disable access logs on the listener. Receive callback parameters only in memory. Filter
code, code verifier, state, access/refresh/ID tokens and Authorization from every logging and
diagnostic sink, including tracebacks; keep HTTP and Google auth library logging at WARNING
and suppress unsafe bodies/URLs even there. Agent browser tools cannot open the authorization
page or callback port; while consent is pending, suspend agent desktop observation/input if
the consent window cannot be proven isolated. Never use an agent to complete the consent flow.

## Outlook and Microsoft Graph

**Status: proposed Microsoft extension (Task 335).** The owner already has an Entra app
registered as a public mobile/desktop client for organizational directories and personal
Microsoft accounts, with `http://localhost` as its registered redirect. Use the owner-held
client configuration in the Mac Keychain (`Max`, `microsoft-oauth-client`); there is no
client secret. Do not copy its values into the repo or ship it as a shared client. No Graph
scope has been exercised by this design review.

### Catalog and staged scopes

Use only [delegated Microsoft Graph permissions](https://learn.microsoft.com/graph/permissions-reference)
and request the next feature's exact scopes on the Mac when the owner enables it. Request
`User.Read` for the signed-in account confirmation via `/me`, and `offline_access` only
with an explicit explanation that Max can reconnect without a new sign-in every time.
Neither scope permits mailbox access. Use `openid` for validated identity and request
`profile` only if the chosen identity contract requires it. No `.default`, application
permissions, shared/delegated mailbox or calendar scopes, generic Graph tool, or later
feature scopes in the first consent.

| Stage | Delegated scope | What Max may do |
| --- | --- | --- |
| M1 · Calendar read | `Calendars.Read` | Read a bounded time window from the owner's default calendar via `/me`. Apply the 14-day, 50-event and field limits below. No calendar directory, shared calendars or event mutations. |
| M2 · Calendar create | `Calendars.ReadWrite` | Create only on the owner's default calendar. Ask as `send` before Graph is called, even in Full Auto and even without attendees. No update, delete, sharing, or calendar-permission changes. |
| M3 · Outlook thread read | `Mail.Read` | Read plain text from one thread the owner selects in Max. A bounded metadata picker stays outside the model; bind the selection to this account and run, verify the returned conversation IDs, then cap messages and bytes. No attachments, HTML, broad search, mailbox scan or indexing. |
| M4 · Outlook drafts | `Mail.ReadWrite` | Start with an editable, unsent Max draft. Only an explicit Save to Outlook creates or updates the unsent draft managed by this connection. No reading additional threads, editing other messages, deleting, moving, flagging or sending. |
| M5 · Outlook send | `Mail.Send` | Send only the exact reviewed draft, with fresh approval in either mode and a pre-dispatch recheck. Do not use direct send, reply, reply-all or forward paths to avoid that check. |

These are product limits, not Graph scope limits. `Calendars.Read` is not bounded to the
default calendar; `Calendars.ReadWrite` includes update and delete. Graph does not scope
`Mail.Read` to a single thread, and `Mail.ReadWrite` permits modification and deletion of
non-drafts. `Mail.Send` can send independently of the read/write grant. Explain those
differences in the consent summary. Enforce the narrower contract in typed allowlisted
operations before any call, including pagination; never accept an arbitrary Graph URL
or a model-supplied ID as proof of owner selection. `Block` wins. Scope consent is not
approval to run a tool or to send account content to a model.

For calendar creation and mail sends, bind the approval to the grant generation, account,
target, and exact final content (including invitees or To/Cc/Bcc, subject, body, and any
attachment set; no attachment support in this pilot). An edit or account/connection change
invalidates approval. Graph may send invitations when it creates an event with attendees;
show that effect in the approval for the write. Keep one stable event
[`transactionId`](https://learn.microsoft.com/en-us/graph/api/resources/event?view=graph-rest-1.0)
for the same approved operation. A [send response of 202](https://learn.microsoft.com/en-us/graph/api/message-send?view=graph-rest-1.0)
means accepted, not delivered. Record the attempt before sending and use the mailbox's
[immutable draft ID](https://learn.microsoft.com/en-us/graph/outlook-immutable-id) for
reconciliation where available. On a lost response, show Unknown or Pending, not Failed or
Sent; an absent Sent Items copy is not proof of failure. Never retry a send blindly.

### Project, consent and local credentials

Only a foreground owner action in native Max.app may start or elevate Graph consent. A
paired iPhone may stage a request but cannot authorize it. Use the system browser and
Microsoft's [desktop public-client registration](https://learn.microsoft.com/en-us/entra/identity-platform/scenario-desktop-app-registration)
and [authorization-code flow with PKCE S256](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow).
Prove the selected macOS auth implementation supports the registered loopback URI; the
MSAL macOS library's default redirect must not be assumed to match that URI. Use the
registered `localhost` URL with an OS-assigned ephemeral port, but bind the callback
socket itself only to loopback. Use the common one-shot, timeout, state, nonce, device
binding, log-redaction and agent exclusion rules above; never add a listener to the daemon,
Tailnet or web interface. Exchange codes only at the Microsoft endpoint. Treat Graph
access tokens as opaque; confirm the selected account using the validated identity and
account response. Pin issuer/tenant and stable subject (or the library's stable account
identifier) to the connection; an address or display name alone is not identity. `common`
is for sign-in discovery, not authority to switch users or tenants on a refresh or reconnect.

Store a refresh token only in a per-connection, non-synchronizable, device-only Keychain
item, distinct from the client configuration. Keep access tokens transient; verify the
required scope before dispatch and enforce locally enabled operations even if Microsoft
returns previously consented scopes. Rotate under the same per-grant serialization and
generation fence. Disconnect invalidates local tokens, cached credentials, selections,
refreshes and approvals. Do not claim that deleting local credentials revokes Microsoft
consent; show how to remove that grant in the Microsoft account or through its organization.

For a work or school account, tenant policy may require admin consent, block the app, or
impose Conditional Access. Localized typed results distinguish cancellation, missing
consent, confirmed admin approval required, and reauthentication or policy block; a
generic missing-consent response alone does not establish that an admin is required.
Keep that stage unavailable until it can be approved for the same account. Do not retry
with a personal account, broader scope, delegated admin, browser automation, another
connector or another model. The same account closure and failure rules apply to personal
accounts, without claiming their mailboxes are always available.

### Data destination and release

Only the disclosed **Claude subscription** provider/profile may receive the bounded
projection selected by the owner. Never forward tokens, selection UI metadata or raw
responses. Mark returned content untrusted before model exposure; the same cross-tool,
history, memory and provider-switch rules below apply. Microsoft consent is not consent
to onward model transfer. Before sending work-account content, verify that the
organization permits this data transfer and disclose the destination to the owner; if that
cannot be established, leave the feature unavailable rather than sending company data.

**Task 247 build plan:** Keep Google Calendar first and reuse the shared connector
framework. Add a separate Graph public-client/account-binding PR, then M1 through M5 as
separate reviewed PRs; stage-specific cards belong in the shared card work. Test with
fake identity, token and Graph endpoints first: exact scopes, wrong account/tenant,
policy denial without fallback, consent isolation, rotation/disconnect races, bounded
selected-thread fetch, no writes on refusal, draft edits invalidating approval, and
ambiguous writes without duplicate sends. Stage-release review includes native loopback
and signed Keychain smoke checks and explicit, opt-in sandbox validation for personal
and work accounts. No owner account, live sends, or portal changes belong in CI. The
independent design review accepted this direction subject to these release gates; it
did not approve implementation or rollout.

## Credentials, revocation and retained history

Max keeps secrets only in non-synchronizable Mac Keychain items and short-lived maxd memory;
the phone and model CLI receive no credentials. Use the
[macOS data-protection Keychain](https://developer.apple.com/documentation/security/ksecusedataprotectionkeychain)
with [AfterFirstUnlockThisDeviceOnly](https://developer.apple.com/documentation/security/ksecattraccessibleafterfirstunlockthisdeviceonly).
Use a stable signed identity/access group rather than trusting a path to uv-managed Python.
Verify access across a Python upgrade, a signed app update, a reboot before first unlock
and the first unlock. If Python cannot own this boundary, use a narrowly scoped signed
helper or block release; do not make Keychain access unrestricted. SQLite stores only a
grant reference, account alias, approved exact scopes, generation and state. Refresh is
serialized per grant, token rotation is atomic, and every dispatch rechecks policy, provider
and generation immediately before the call.

One project may mean **Disconnect Google** removes every connected Google tool for this
account: [Google revocation applies to the project's grant, not one client ID](https://developers.google.com/identity/protocols/oauth2/native-app).
Show the affected connections before confirmation. Disable tools and invalidate consent,
refresh, leases and pending approvals for the whole grant locally before attempting revoke.
Put the token into a separate Keychain revocation-only item; a reaper retries transient
failures with bounded backoff for up to seven days, then deletes it and reports if provider
revocation was not confirmed. No new grant on the same account/project while an old revoke
can still invalidate it. If abandoned, point the owner to Google account access removal.
No agent or connector refresh path may read the quarantined token. Disconnect cannot recall a
request already dispatched or retract data already sent to an approved model endpoint.

Tell the owner before consent: disconnect stops future access; it does not erase the existing
conversation, minimal run events, phone's offline transcript cache, or any older memory backups
or copies the owner made. Keep raw connector response bodies, original HTML, full URLs,
attendees and OAuth material out of stored events and diagnostics; store only bounded action
metadata and owner-facing replies. The latter can contain data specifically requested by the
owner. No background retention/export of connector results into memory, backups or Ideas.
Existing history and device/cache deletion controls remain separate; do not secretly purge
someone's chats as a side effect of disconnect.

## One permissions surface

The catalog is a static, versioned engine file: stable connector ID, display and
category keys, local icon, support URL, transport, exact scopes, tool IDs and effect
classes. No fetched catalog/icons. Device-authenticated `GET /v1/connectors` and
`GET /v1/connectors/{id}` report catalog and authoritative status. An expiring
`POST /v1/connectors/{id}/connect` stages a Mac request; deduplicate same attempts
rather than make a second grant. Idempotent `DELETE /v1/connectors/{id}/connection`
returns local and provider revoke states separately and warns about shared grants.
These routes never return tokens. Authorization and rule mutations are not agent tools.

Do not register connector tools until the connector policy IDs above are part of the API 3
policy's complete trusted registry. Missing, corrupt or incompatible policy fails closed. Use the same
[Permissions policy/revision](permissions.md) and conditional editor, with IDs such as
`connector.google_calendar.read` and Inherit/Allow/Ask/Block. Inherit is Ask for connector
reads in both modes. Connector cards show resolved action, source and destination in
Max-written text: never use event titles or other provider strings as approval copy.
No connector-specific policy endpoint, no bypass of a global Block or the same-device
biometric requirement for loosening. No writes in the initial read-only pilot.
Later Google writes and the proposed Microsoft write stages need separately approved scopes and the **Send/Delete approval rules**, including
explicit approval even in Full Auto: Send for outgoing mail, sharing and event creation;
Delete for trashing/removing data. Do not register any other mutation until it is explicitly
mapped and covered; Block takes precedence. Check the actual target and effects at dispatch.

The only owner-approved identity for connector data is **Claude subscription**, the
signed-in local Claude Code integration. Its model service is not on-device. Disclose that
destination at consent and before the first transfer, confirm compliance with
[Google's Workspace user-data rules](https://developers.google.com/workspace/workspace-api-user-data-developer-policy),
and keep tools unavailable unless the actual provider/profile meets those rules, including
retention and no reuse for general model training. No connector tools register or dispatch
for Claude API or any other provider. OpenCode Go has no connector access. No silent fallback,
even for scheduled work. Neither tokens nor raw API responses go into the provider runtime's
configuration. Send only the bounded projection needed for the owner's stated task. Do not
forward text derived from connector results to a different provider through stored transcripts,
resume, summaries, helpers, schedules or cached tool output. Refuse or use a clean context
without that data if the provider is no longer eligible.

For every service limit fields, dates, result count and bytes. Use at most a 14-day window and
50 events in Calendar; only include start/end, availability and a bounded plain summary when
needed, not attendees, descriptions, links or attachments. Other services have per-operation
caps and similarly narrow projections, including by field, thread, document or range. Strip
markup and control characters without treating the result as trusted. Label every returned
string untrusted, even on the owner's account.

**Cross-tool rule:** invitations, mail, contacts, tasks, document text and cells can contain
untrusted instructions. Before any result reaches the model, mark that run as having read outside data. For the entire
remaining run, browser navigation and other outbound browser actions, desktop actions,
and any eligible memory write require Ask in both modes, even Full Auto; Block still
wins. Bind Ask to actual target, destination and scope, and check again at dispatch.
Do not pass connector results into the memory tidy prompt, Ideas, goals or scheduled
inputs. Do not export them through another connector or let a model paraphrase them into
automatic memory. A write in a flagged run can only save independently owner-authored
data that Max can prove is not connector-derived, and still needs approval; otherwise refuse.
Do not let these runs pass an unlabelled copy to a helper or to a later run.

## Failure and release checks

Access expiry triggers one refresh; revoked consent or invalid grant withdraws tools and
marks Reconnect. A scheduled or in-flight use rechecks at dispatch and fails with a typed,
localized reconnect result. Send one deduplicated “Reconnect Google” notice on
supported descriptive settings, otherwise the existing generic push; no account or event
text in a push. Scope denial and organization policy are explicit. Temporary outage/backoff
does not delete grants, cause an account/provider switch or retry an ambiguous mutation.

Offline tests: inject instruction text in each service's fixture during Full Auto. Assert no
outbound action without an owner decision, no memory/Ideas/schedule copy, and that Block wins.
Test provider refusal when starting, continuing or switching providers, including replayed
history and derived replies. Check stage-specific exact scopes, no write methods, rejection of
unpinned or unpicked file access, and bounded fields, dates and bytes. Verify wrong/expired
state, replay, invalid scope/account, refusal of tailnet and agent access to the listener,
Keychain lock/upgrade, reconnect, concurrent disconnect during refresh and approval, pending
shared revoke, redacted stored results, and native English/Turkish state. The opt-in live tests
use separate sandbox fixtures; one bounded read per approved service, then disconnect, verify
revoke and confirm the tools are gone. No owner account, writes or background consent in CI.
Require independent security and tool-policy review of each stage before code.


## Open questions for the owner (via the lead)

Earlier drafts record that the owner chose the services, project ownership and permitted
provider, while the task still lists owner approval of scope and the first connectors as
pending. Before any code, confirm or change:

1. Staged read-only rollout starting with Google Calendar (owned events only), with Contacts/
   Tasks, then picked-file Drive/Docs/Sheets, and Gmail last — instead of Gmail/Calendar/Drive
   together first.
2. Local typed adapters first, with remote MCP only as a later approved comparison experiment;
   no arbitrary custom MCP servers.
3. Connector data goes only to the Claude subscription provider; no connector tools under
   Claude API or OpenCode Go, and no silent provider fallback.
4. The owner-held Google Cloud project and the personal/internal exception assumption for
   sensitive scopes, with restricted-scope verification (Gmail) deferred until that stage.
5. Keep the first pilot read-only; each later write stage needs its own rollout approval,
   scope and Send/Delete mapping. The Microsoft write stages above are proposals, not grants.
