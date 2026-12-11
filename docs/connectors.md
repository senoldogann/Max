# Connectors: a small, owner-approved catalog

**Status: proposed.** Task #131, revised after OAuth and tool-policy review. No behavior changes.
[Permissions](permissions.md) reserves the Connectors row as a placeholder in its first release.
Connecting accounts is a later release. The owner chooses the project, pilot scopes and data
destinations after independent review; this note does not authorize implementation.

## Catalog and pilot

A connector is a known account, with a small set of tools and a revocable grant. Mac and iPhone
share **Available** and **Connected** tabs, search, Featured and category sections, shipped
brand icons and a one-line description. Connected shows the daemon's actual state. Both UIs use
English and Turkish for Connect / Bağla, Finish on your Mac / Mac’inde tamamla, Connected / Bağlı,
Reconnect / Yeniden bağla, Disconnect / Bağlantıyı kes, and Temporarily unavailable /
Geçici olarak kullanılamıyor. Show the data, permission and retention summary before consent.

- **Google Calendar first:** one built-in operation, list events from the owner's primary owned
  calendar. Use [calendar.events.owned.readonly](https://developers.google.com/workspace/calendar/api/auth),
  a sensitive Calendar event scope. [Events:list](https://developers.google.com/workspace/calendar/api/v3/reference/events/list)
  accepts it and supports the literal `primary` calendar. Do not list the account's calendars
  with that token; [CalendarList:list](https://developers.google.com/workspace/calendar/api/v3/reference/calendarList/list)
  has separate scopes. Additional calendars and invitation/event writes are out of scope.
- **Gmail later:** a separate review before reading a selected thread. [gmail.readonly](https://developers.google.com/workspace/gmail/api/auth/scopes)
  is restricted. Beyond an applicable personal-use or internal exception, submit it for
  [restricted-scope verification and any required CASA assessment](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification).
  Do not treat personal use as permission to share mail with a model, or enable sending or editing.
- **Drive is not in this proposal's catalog or acceptance:** [drive.file](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)
  is neither sensitive nor restricted and narrows access to selected files, but the
  [standard web Picker](https://developers.google.com/workspace/drive/picker/guides/web-picker)
  needs an OAuth access token in browser JavaScript and a configured origin. No such origin or
  browser-token boundary is approved. Neither hand a credential to JavaScript nor substitute
  the broader all-Drive scope. Revisit in a separate proposal.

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

## Project and consent

Propose a single owner-held Google Cloud project, **max-owner-connectors** (working name,
not provisioned). Use an installed desktop client, External / In production, unverified
and for the named owner's personal use only, subject to Google's applicable exception and
owner approval. No distribution or public onboarding. An authorized Workspace organization
could choose Internal instead; do not assume eligibility. Keep a separate sandbox Testing
project for validation. [External Testing refresh tokens generally expire after seven days](https://developers.google.com/identity/protocols/oauth2);
weekly reconnect is not the personal release plan. Install the actual project and client IDs
through owner-held local settings; never check them in. If the owner’s desktop client has a
credential, keep it in Keychain, not in CLI arguments, env, repo or config. Verify the
scope classifications and project consent status in the owner's console before sign-off.

A paired iPhone may request a short-lived connection, not start OAuth. Only an explicit
click in native Max.app on the Mac starts consent. Show the expected account, connector and
requested scopes, then open the system browser using the documented
[desktop flow](https://developers.google.com/identity/protocols/oauth2/native-app): PKCE S256,
one-use state bound to the connector and authorized device request, `prompt=consent`,
`login_hint` and `include_granted_scopes=false`. A login hint is not an identity check.
Verify the OAuth/identity response against the expected account, issuer, audience and nonce
as applicable; reject missing required scopes or unexpected extra scopes without storing a
grant. Never silently replace the account on reconnect or combine a grant with broader scopes.

Use a separate, one-shot listener bound to **127.0.0.1** on an OS-assigned ephemeral port, not
`localhost`, not either served port, and never mounted in the main daemon router. No Tailnet
proxy route, web relay, embedded browser or paste-a-code flow. One callback request consumes
the attempt, valid or not; otherwise close after ten minutes, cancel, or device revocation.
Disable access logs on the listener. Receive callback parameters only in memory. Filter
code, code verifier, state, access/refresh/ID tokens and Authorization from every logging and
diagnostic sink, including tracebacks; keep HTTP and Google auth library logging at WARNING
and suppress unsafe bodies/URLs even there. Agent browser tools cannot open the authorization
page or callback port; while consent is pending, suspend agent desktop observation/input if
the consent window cannot be proven isolated. Never use an agent to complete the consent flow.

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

Do not register connector tools until the API 3 policy and its complete trusted registry
are active. Missing, corrupt or incompatible policy fails closed. Use the same
[Permissions policy/revision](permissions.md) and conditional editor, with IDs such as
`connector.google_calendar.read` and Inherit/Allow/Ask/Block. Inherit is Ask for connector
reads in both modes. Connector cards show resolved action, source and destination in
Max-written text: never use event titles or other provider strings as approval copy.
No connector-specific policy endpoint, no bypass of a global Block or the same-device
biometric requirement for loosening. No write tools in the pilot. Future send or share
also meets Send; trash/delete meets Delete; other mutations always ask until formally mapped.

Each connector has an owner-approved allowlist of provider identities/profiles whose data
handling complies with [Workspace user-data rules](https://developers.google.com/workspace/workspace-api-user-data-developer-policy).
Default is empty. Tools do not register or dispatch for unapproved providers, including
scheduled work pinned to another provider. No silent fallback, regardless of run mode.
The Calendar tool uses the primary calendar only, a bounded 14-day window and at most
50 items. Request only start/end/availability and a bounded plain summary when needed;
omit attendees, descriptions, links and attachments. Strip markup/control characters,
bound lengths, and label all returned strings untrusted, even on the owner's calendar.

**Cross-tool rule:** unsolicited invitations can contain untrusted instructions. Before
any result reaches the model, mark that run as having read outside data. For the entire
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
localized reconnect result. Send one deduplicated “Reconnect Google Calendar” notice on
supported descriptive settings, otherwise the existing generic push; no account or event
text in a push. Scope denial and organization policy are explicit. Temporary outage/backoff
does not delete grants, cause an account/provider switch or retry an ambiguous mutation.

Offline tests: inject instruction text in a Calendar invite during Full Auto. Assert no
outbound navigation occurs without an owner decision, no memory/Ideas/schedule copy, and
that Block still wins. Check wrong/expired state, replay, invalid scope/account, refusal of
tailnet and agent access to the listener, keychain lock/upgrade, reconnect, scoped provider
refusal, concurrent disconnect during refresh and approval, pending shared revoke,
bounded/redacted stored results and native English/Turkish state. The opt-in live test
uses a dedicated sandbox Google account and fixture primary-calendar event; read one
expected result, disconnect, verify revoke and that the tool is gone. No owner account,
writes or background consent in CI. Require independent security and tool-policy review
and the owner's choices before code.
