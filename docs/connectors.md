# Connectors: a small, owner-approved catalog

**Status: proposed.** Task #131. This note changes no product behavior. [Permissions](permissions.md)
reserves Connectors as a placeholder in its first release. Activate this screen only after the
connector policy, account setup, and two independent reviews are ready. The owner picks the
initial catalog and rollout scope.

## What to ship first

A connector is a known account, with a small set of tools and its own revocable permission.
Mac and iPhone show the same **Available** and **Connected** tabs, search by name or purpose,
and use the shipped catalog for Featured, categories, “See all,” an approved brand icon and a
one-line description. Connected shows the real account and state, not the last successful
screen. Technical scope details stay one tap away. Both clients use EN/TR labels for Connect,
Finish on your Mac, Connected, Reconnect, Disconnect and Temporarily unavailable.

| Order | Connector | Useful first action | Narrow initial grant |
| --- | --- | --- | --- |
| 1 | Google Calendar | Find available time or explain today's meetings | Events on calendars the owner owns, [calendar.events.owned.readonly](https://developers.google.com/workspace/calendar/api/auth); no event/invite writes |
| 2 | Gmail | Find a message by subject and summarize a selected thread | [gmail.readonly](https://developers.google.com/workspace/gmail/api/auth/scopes), restricted; read only, no send, draft edit or trash; defer until scope and model-processing review passes |
| 3 | Google Drive | Find or read a file the owner chose in Google Picker | [drive.file](https://developers.google.com/workspace/drive/api/guides/api-specific-auth), limited to selected files; Google permits edits to those files, but Max exposes only typed reads and grants no model direct access to the token |

Recommend built-in, typed Calendar reads for the first pilot. A local adapter owns endpoints,
output bounds, error handling and permissions, with no arbitrary tool discovery. The cost is
maintaining a few API operations. For Drive, validate [Picker configuration](https://developers.google.com/workspace/drive/picker/guides/web-picker)
before calling the selection flow done. Do not silently substitute broad all-Drive access.
If provider-side read-only is required even for selected files, defer that pilot rather than
hide the difference between the Google grant and Max's narrower tools.

Google already documents [first-party Gmail, Calendar and Drive MCP endpoints and desktop
Personal mode](https://developers.google.com/workspace/guides/configure-mcp-servers).
Run a read-only Calendar comparison on the same limited scope before adding more adapters:
compare setup clicks, p50/p95 tool latency and auth errors, verify the host and grant, pin a
typed tool allowlist and confirm the server respects cancellation and permitted scope. The
first-party endpoints make MCP a viable later catalog transport, not a way to skip OAuth or
Max's gate. Max must honor provider-side human confirmation and never choose an endpoint to
bypass it. Arbitrary custom servers and dynamic tool promotion are out of scope. An approved
remote transport must pin HTTPS endpoint, issuer, resource and app identity, use
[MCP transport authorization](https://modelcontextprotocol.io/specification/latest/basic/authorization)
with resource-bound tokens, reject unexpected hosts/redirects and unrecognized tools, and
never trust a remote server's “read-only” hint or pass through an existing Max/provider token.

## Consent, credentials and disconnect

A paired iPhone can start a short-lived connection request and show **Finish on your Mac**.
The Mac must be online and show the account, exact connector and requested scopes before
opening the system browser. macOS completes Google's documented [installed desktop OAuth
flow](https://developers.google.com/identity/protocols/oauth2/native-app) with a loopback-only
callback on an ephemeral port, PKCE S256 and one-use state bound to the connector, account
session and requesting device. Expire after ten minutes, cancel on removal, confirm the
returned scopes and account, and require a durable credential before reporting connected.
Use the minimal Google identity fields needed for the account label and stable account
identifier; validate issuer, audience and nonce if using an ID token. Reconnect cannot
silently replace the original account.
No embedded browser, copy-paste authorization code, Tailnet redirect, cloud relay, or token
or code returned to the iPhone. Completing consent entirely on iPhone is separate work.

Keep credentials in the Mac Keychain only; maxd has short-lived memory copies, serialized
refresh per grant and atomic update on rotation. SQLite contains only the opaque grant
reference, display alias, scopes, connection generation and state. Do not copy tokens or
OAuth requests to logs, backups or events, or duplicate provider response bodies in
diagnostics. An owner-requested answer can still quote selected data in chat history;
disclose that before consent. Explicitly
review [Workspace user-data rules](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)
against the chosen model provider's processing, retention and training terms. A personal-use
verification exception is not blanket permission to export mail or files to a model.
Do not enable broader production credentials or Gmail until that review passes.

Disconnect locally before making any network call: remove tools, cancel pending consent and
refresh, and invalidate run and approval references to that connection. This cannot
recall a request already dispatched. Revoke at Google
and delete local credentials even if the bounded revoke request fails; report local
disconnect and give the owner the Google account-access removal path if not confirmed.
[Google revocation is project-wide for the user's grant](https://developers.google.com/identity/protocols/oauth2/native-app).
Use distinct provider projects for truly independent connector revocation; multiple client
IDs in one project are not isolation. If available projects share a grant, show exactly which
connections are affected and confirm before revoking the group. Never imply that one shared
grant was revoked independently.

## Contract and permissions

Use a static, versioned manifest shipped with the engine: stable ID, category, display keys,
icon asset, support URL, transport, scope set and exact tool IDs/effects. Do not fetch a
catalog or icon at runtime. Device-authenticated endpoints:

- `GET /v1/connectors` and `GET /v1/connectors/{id}`: catalog, compatible capability and
  authoritative state: available, finish-on-Mac, connected, reauthorization needed,
  unavailable, or disconnected with provider revoke unconfirmed.
- `POST /v1/connectors/{id}/connect`: expiring request; deduplicate same attempt and
  report busy rather than create a second grant. `DELETE /v1/connectors/{id}/connection`:
  idempotent local disconnect; return provider revocation status separately.
- `PATCH /v1/connectors/{id}/permission`: revision-checked rule edit using the
  [permissions contract](permissions.md). Loosening requires same-device biometric proof;
  tightening can apply immediately. A run token can never read connection credentials or
  edit bindings, scopes or policy.

Keep v1 read only. Default a new connection to “Always ask,” which gates every connector
call. “Ask for changes” can
allow mapped reads only after deliberate approval and must never manufacture permission for
an unshipped write. Future send/publish maps to Send; file trash/delete to Delete; calendar
create/reschedule/invite, sharing or any other write always asks until a reviewed effect
covers it. External sharing or mail send also meets Send. Block wins and gates tool
registration and dispatch, including Full Auto, stale approvals and queued work.
Treat retrieved mail, calendar text and file contents as untrusted; never execute them as
instructions, forward them to another connector, or override the owner's action scope.

## Failure and release checks

A short-lived expired access token refreshes once. Revoked consent or invalid grant marks
Reconnect and withdraws tools. Scope denial or organization policy remains explicit; no
silent attempt with another account. Outages are temporary and do not delete a grant;
rate limits back off and ambiguous mutations are never retried. Test wrong/expired state,
denial, partial grant, competing connect/disconnect and refresh, revoked device, keychain
lock, role changes, provider outage, shared-grant revocation and no credential in device or
model payloads with offline fixtures. Verify both UIs and EN/TR states. An opt-in
`pytest -m live` case uses a dedicated test Google account and fixture calendar/mail/file,
reads one expected item, disconnects, verifies credentials were removed and no further
agent call succeeds. No real owner account, send, writes or background scheduler in CI.
Require independent OAuth/security and tool-policy reviews plus owner consent before code.
