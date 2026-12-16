# Vault: Chrome import, passwords, cards and autofill

Status: password fill shipped with task 310 (PR #321); address/personal_info
fill by autocomplete role with task 376 (first fill per host asks); cards design only. Feature queue item 1 (owner, 2026-12-10): import Chrome passwords,
history, sessions and cookies; the agent may autofill and use those passwords; the owner may add
passwords, payment cards, addresses and personal info. This note covers the vault and autofill;
history import is a separate, non-secret design (`docs/architecture/chrome-history.md`).
v2 after patch 230 was rejected.

## Lead rules (non-negotiable)

1. The model never sees a password or card number. The engine fills a vault entry into a field by
   reference (`fill_secret(ref, field)`). The trail records that a secret was filled and its
   length; the model does not even get the length.
2. Every saved-card payment needs a one-tap owner approval, even in `full_auto`. With SOUL.md
   writes this is an exception to "full_auto never asks", because a prompt-injected page could
   otherwise spend.
3. The vault lives in the macOS Keychain. Import runs only with Chrome closed and only with
   explicit owner consent in the Mac setup.

## Where we are today (verified on main 6f6c4d4)

- Max's Chrome does **not** use the real `Chrome Safe Storage` key. Playwright 1.65's default
  switches include `--use-mock-keychain` and `--password-store=basic`; `launch.py:28` drops only
  `--enable-automation`. So the profile-seeding premise — and `import_cookies.py`'s own docstring
  claim of a shared key — is wrong today, and anyone who can read `chrome-profile/` can decrypt
  Max's cookies with a public constant. Build task 0 (task 305, PR #295) drops both switches for
  branded Chrome; the bundled Chromium in tests and CI keeps them so test runs never touch the
  login Keychain. Nothing here may assume the shared key until the experiment confirms it.
- Screenshots leak: `browser_screenshot` returns the PNG to the model
  (`agent/tools/browser_files.py:112-121`); `desktop_look` reads every field's value except
  `AXSecureTextField` (`desktop/view/nodes.py:34`); `hide_values`
  (`browser/snapshot/options.py:195`) has no caller in `src`. Section (b) specifies the guards.
- "Max never types into password fields" is prose only (`docs/architecture/agent/approval-gate.md:24`): no check
  exists in `classifier.py` or `act.py`. Task 225 builds that refusal; it is this design's
  prerequisite, not an existing guarantee.
- The approval gate classifies the resolved target; page text is untrusted data. Typing into a
  card/CVC/IBAN field already classifies as payment (`agent/gate/classifier.py`).
- Log redaction matches top-level keys only (`json_logging.py:53-60`); nested values pass through.

## (a) Vault data model and Keychain shape

Entry kinds: `password`, `card`, `address`, `personal_info` (name, email, phone, date of birth as
separate labelled fields).

| Where | What |
| --- | --- |
| Data Protection Keychain, team-prefixed access group (Max.app already declares one, `apps/project.yml:71-77`), `AfterFirstUnlockThisDeviceOnly` | The secret value(s) as one JSON blob per entry: password; card number + expiry + CVC; address lines; personal-info fields. Nothing else. |
| SQLite (the one store file) | Metadata only, never values: id, kind, label, top-level host (passwords), username hint, card brand + last4, source (`chrome`/`owner`), created/updated, last-used. |
| Model-visible | Only the metadata row plus an opaque `ref`. No value, no length, no Keychain account name. |

Keychain access goes through a signed Swift helper app bundle inside Max.app (e.g.
`Contents/Helpers/MaxVault.app`; restricted entitlements need a provisioning profile, so a bare
binary will not do). Items created through `/usr/bin/security` trust `security`, so any same-user
process — including `desktop_act` typing `security find-generic-password -w` into Terminal in
`full_auto` — reads them silently, and `-w <value>` leaks into argv; the unsigned uv Python
cannot hold a stable ACL either. Therefore:

- Helper protocol is JSON over stdin/stdout, never argv. MaxAgent passes the helper path in one
  env var; if it is missing or the helper fails, the vault is unavailable — no fallback, and no
  "cache decrypted values in memory" fallback either.
- The helper, not Python, reads Chrome's Safe Storage key and performs the whole extraction, so
  that key never enters Python.
- Owner-added entries are written by Max.app directly, never through a maxd HTTP API.
- Honest limit: other same-user processes can still launch the helper. The access group stops
  other teams' apps and the `security` CLI path; it does not stop same-user code that finds the
  helper. Keychain Access is hard-denied to desktop control for the same reason.
- The Keychain account is decoupled from the model-visible ref (random account, mapping only in
  SQLite), so a leaked ref names nothing in the Keychain.
- Deleting an entry deletes the Keychain item first, then the row; uninstall and entry delete
  also remove the helper's items. A row whose item is missing fails closed and is surfaced in
  the Mac UI, never silently refilled from Chrome. Every cross-store write and delete
  journals its intent in SQLite (`vault_pending_ops`) before the helper is called, and the
  next start replays only that journal (task 427); items a crash orphaned before the
  journal existed stay in the Keychain unread and unused — nothing sweeps them, because a
  listing cannot tell an orphan from another install's live item. A username is metadata the model needs to pick
  between accounts on one host; the owner can replace it with a label at import. Card expiry is a
  value, not metadata.

## (b) `fill_secret(ref, field)` contract

- `vault_list` is limited to the current tab's top-level host and returns metadata rows (ref,
  kind, label, host, username hint, brand/last4). That is the only way the model learns refs.
- Binding: passwords bind to the top-level origin (exact host, https only). Cards bind approval
  to the top-level merchant host; the field's frame may be that host or a fixed payment-processor
  allowlist (Stripe, Adyen, Braintree — cross-origin card iframes are the norm), and the approval
  card shows both hosts. The first `address`/`personal_info` fill per host asks.
- Fill path, in order: read the secret from the helper first; then, in Python, resolve the
  element's frame and require it to be the main frame or a frame whose own URL passes the
  origin check (exact host, https, default port) — the secret never travels through a
  Playwright evaluate argument, so a page script cannot intercept it with a setter on
  `Object.prototype`. The frame is found by CDP on the full href (URL plus fragment), so
  `/login#signin` pages and two frames at one URL resolve correctly, and an ambiguous frame
  fails closed. The fill itself runs in an isolated world (`Page.createIsolatedWorld`,
  world `max-fill`) in that frame: it marks the resolved element, then requires exactly one
  marked element whose tag/type/autocomplete/box match the facts Python read, checks the
  frame origin is non-opaque and allowed, the top-level origin equals the entry host, the
  frame is not `about:blank`, `data:`, `blob:` or srcdoc, the DOM type/`autocomplete`
  matches the entry kind, and the field is visible; the same isolated evaluate sets the
  value with the native setter and dispatches `input`/`change`, then checks the final
  value length. Any failure in the isolated world — including a navigation, a frame detach
  or a renderer crash during setup — returns `fill_failed`; there is no main-world
  fallback. One check function — owner control, then the gate's live check — runs
  before the field is resolved and again right after `Page.createIsolatedWorld`,
  immediately before the call that carries the secret, with no await in between, so
  a Stop, a policy change to Block or the owner taking control while the secret is
  read or while the snapshot resolves the field still refuses the fill. The entry's
  metadata is read before the gate (no secret), so a host mismatch refuses before
  the gate is asked, and the URL the gate judged travels into the fill: a page that
  moved on refuses as changed. Errors return as fixed codes, never
  Playwright text. This closes the check-to-type race of key-by-key typing after one
  focus. If a card field's formatting needs key events, the build task must say how it
  handles that inside the same atomic step; key-by-key typing of a secret is not
  acceptable.
- The tool result is only `{filled: true, kind, host}`. The run keeps the filled value (or a
  hash plus its digit forms) in memory for redaction — it does not "drop it" — and a pure
  redaction function strips the value and its encoded forms — WHATWG form encoding,
  `quote_plus`, and JSON-escaped, the encoded forms matched case-insensitively — from
  every model-bound string for the rest of the run: snapshot, read, find, errors, URL, title,
  approval text. The digits-only, spaced and dashed forms are redacted only for
  card-like values, not for passwords.
- Limits, stated plainly: the redactor matches fixed literal forms of the filled value only
  (the value, its encoded forms above, and — card-like values only — its digits-only,
  spaced and dashed forms). A page on the entry's own origin receives the value and can
  echo it in any form — in page text, in a URL, in a request body — which no redactor can
  cover. The redaction list lives for one run only: a later run can see an echo the first
  run left behind, for example a password a site left in a URL. The screenshot mask covers
  fields, not page text: a value the page echoes outside a field is visible in a
  screenshot, and `desktop_look` screenshots of the visible Max Chrome window are not
  masked after a fill — their text goes through the redactor, the image does not.
  Non-UTF-8 charsets (for example Latin-1 form encoding) are not covered by the redactor.
- `hide_values` is wired for every field the shared secret rule names (a password type, a
  secret autocomplete token, or a name like "Şifre" or "One-time code") and every `cc-*`
  field, always, not only after a fill. After a fill on a host, `browser_screenshot` on
  that host is refused for the rest of the run — the page may show the filled value where
  no mask covers it, and the owner can take control and look; on other hosts, a screenshot
  on a run with a registered secret uses `page.screenshot(mask=…)` over every password
  and filled secret field, and is refused when the mask cannot be built. `desktop_look`
  on the browser app is refused after a card fill until the tab leaves the host or the
  run ends. Playwright tracing is never enabled, and maxd refuses to start with `DEBUG`
  containing `pw:`, with a non-empty `PWDEBUG`, with `DEBUGP` present at all (Playwright's
  transport then prints every protocol message, including the fill call), or with
  `NODE_OPTIONS` carrying an `--inspect` flag (the driver is a Node process inheriting
  that environment, and its inspector can read the same messages).
- Trail: one `run_events` row, type `vault_fill`, data `{ref, kind, host, field_role, length,
  approval_id?}` — length in the trail only. A canary test plants a secret and asserts it appears
  in no log, trail, approval or tool result.
- Task 225's refusal (prerequisite, in progress) refuses *model-typed* text in password fields;
  `fill_secret` carries no text argument, so there is nothing for the model to type, and the
  refusal keeps applying to every `type` step unchanged.

## (c) Chrome import

Two different things are both called "import"; keep them apart:

1. **Profile seeding**: copy encrypted files into Max's profile and let Chrome decrypt. Today
   this does not even work as assumed (mock keychain, above), and seeding `Login Data`/`Web Data`
   would let Chrome autofill with no engine involvement, no trail and no card approval, breaking
   rules 1–2. Seeding stays cookies-only, and only after build task 0 makes Max's profile use
   the real key. Chrome's own saving is turned off in Max's profile through its user
   preferences — `credentials_enable_service` and `credentials_enable_autosignin` off, and
   `autofill.profile_enabled` / `autofill.credit_card_enabled` off, in the profile's
   `Preferences` file (the user-preference form of `PasswordManagerEnabled=false`,
   `AutofillCreditCardEnabled=false` and `AutofillAddressEnabled=false`) — written before
   every launch and every sign-in window, so Chrome does not re-create the seeding path. It
   is not a managed policy: the owner can turn saving back on in the sign-in window's Chrome
   settings while that window is open, and a password saved there stays in the profile; the
   engine turns saving off again before the next start, but does not remove what was saved.
2. **Vault extraction** (the product path): the signed helper reads Chrome's databases as SQLite,
   decrypts each value with the Safe Storage key it read itself, and writes vault entries.
   Scope: `Login Data` plus `Login Data For Account`; `Web Data` `credit_cards`
   (`card_number_encrypted`, `local_stored_cvc`; masked server cards with last4
   only are skipped); addresses are plaintext. Chrome 158 wrote `v11`-prefixed cookie values
   in the task 305 check (not `v10`); confirm the prefix, cipher and KDF by experiment, never
   from memory. A failed decrypt skips that entry and counts it. Import counts and skips
   non-https, non-default-port and `android://` entries.

Consent flow (Mac setup, owner present): pick Chrome profile → tick categories (cookies /
passwords / cards / addresses; history separate) → plain-language warning that values move into
Max's Keychain → confirm. Chrome must be closed (reuse the `SingletonLock` pid check); if Chrome
is running, refuse with "quit Chrome and retry" — never kill it, never copy a live database. The
import copy says click "Allow", never "Always Allow", on any Keychain prompt; afterwards verify
Chrome's item ACL is unchanged. The report lists counts per category and file names/sizes only;
values are never logged.

## (d) Card-payment approval

Detection is by entry kind, not labels: a `fill_secret` whose entry kind is `card` is a payment,
full stop (the classifier's card-field detection remains a second net for model-typed text).
`_always_asks` in `agent/tools/approval_gate.py` gains the card-fill case, category `payment`, so
`full_auto` cannot relax it and a permissions Block still refuses outright.

One approval covers the card's whole field set on that host (number, expiry, CVC), bound to run +
merchant host + ref, expiring with the run. The card shows: merchant host, field-frame host if
different, brand + last4, and the amount "as the page shows it" (otherwise "amount not shown on
page" — never invent one). Re-ask at the Pay press if the host or amount changed. Wording is
"may sign in or charge": fill-never-submits is not true, because pages submit on input, change
or blur. Deny or timeout blocks further card fills in that run. Why `full_auto` still asks: it
trusts the model with reversible actions, but a card fill makes money movable and the page asking
may be prompt-injected; the tap is proof the owner, not the page, wants this payment.

## (e) Experiment protocol (lead runs on the Mac)

Throwaway profile, fake login and fake card — never the owner's real Chrome data.

1. Start the throwaway Chrome with `open -na "Google Chrome" --args
   --user-data-dir="$HOME/max-vault-exp/chrome" --no-first-run` (a plain `open -a` hands the
   arguments to the owner's running Chrome). Use `$HOME`, never sign in to Google or enable sync,
   and check `chrome://version` Profile Path before adding fake data.
2. Add a fake saved password and a fake card (`4242 4242 4242 4242`, future expiry/CVC). Note any
   Keychain prompt; answer "Allow", never "Always Allow".
3. Run two arms — plain Chrome, and Max's exact Playwright launch — each with and without the
   mock-keychain flags, including Cookies. Record: Chrome version; whether copied
   `Login Data`/`Web Data`/`Cookies` autofill/decrypt in the other arm; any prompt text; the
   value prefix (`v10`/`v11`) and KDF parameters as observed; whether `security find-generic-password` from Terminal
   prompts for a helper-created item.
4. Delete `$HOME/max-vault-exp` afterwards.

## (f) Threats and mitigations

- **Prompt injection**: page text is untrusted; the model holds only refs; password fills are
  top-level-origin-bound, so a lookalike host gets nothing; card fills always tap-approve.
- **Malicious page** (hidden fields, wrong labels, frame tricks): the fill runs in an isolated
  world in a frame Python resolved, with no main-world fallback; it checks origin, frame kind,
  DOM type and visibility before setting anything, and fails closed on any setup failure;
  errors are fixed codes.
- **Read-back**: `hide_values` always on for password/`cc-*` fields, run-long redaction of the
  filled value in all its forms, screenshot/`desktop_look` guards after a card fill, no tracing,
  no `DEBUG=pw:`/`PWDEBUG`/`DEBUGP`, canary test over log/trail/approval/tool results.
- **Same-user processes**: helper + access group instead of `/usr/bin/security` items; JSON over
  stdin/stdout, never argv; Keychain Access hard-denied to desktop control; stated honestly that
  same-user code can still launch the helper.
- **Metadata exposure**: labels/hosts/last4 are model-visible by design; keep labels free of
  secrets at import/UI time and say so in the setup copy.

## (g) Build tasks, in order

0. Drop the mock-keychain flags for branded Chrome (task 305, PR #295).
0b. Task 225 password-field refusal (separate task, in progress).
1. Experiment (e); record the result in this file.
2. Signed vault helper (`MaxVault.app`) with entitlement and a live signed test; CI uses a fake
   backend.
3. Store and metadata (SQLite rows, helper-backed item CRUD, delete/fail-closed paths).
4. Passwords-only fill with masking, redaction, the screenshot guard and the debug guard.
   Built by task 310 (passwords only; cards are vault 5): `vault_list` (metadata for the
   current tab's top-level host only) and `fill_secret(ref, field)` (Python resolves the
   element's frame and requires it to be the main frame or a same-origin frame; the fill
   runs in an isolated world in that frame and asserts the frame, the top-level host over
   https, the DOM type/autocomplete and visibility, then sets the value with the native
   setter and dispatches `input`/`change`); fixed error codes, never Playwright text;
   `hide_values` always on for `type=password` and `cc-*` fields; a pure redaction function
   strips the filled value and its encoded forms (digits-only, spaced and dashed forms
   for card-like values only) from every model-bound string for the rest of the run;
   maxd refuses to start with `DEBUG` containing `pw:`, a non-empty `PWDEBUG`, or
   `DEBUGP` present; Playwright tracing is never enabled; one `vault_fill` run event
   `{ref, kind, host, field_role, length}`; both tools mapped in `activity/actions.py`
   and `EXPECTED_TOOLS`.
   The screenshot guard: every screenshot on a run with a registered secret uses
   `page.screenshot(mask=[…])` over every password and filled secret field, and the
   screenshot is refused when the mask cannot be built. The `desktop_look` refusal
   after a fill is card-only, so it waits for vault 5 with the card approval.
5. Card fill and approval in the same build task. Cards never ship without the approval.
6. Extraction import done by the helper.
7. Mac consent UI and owner-add in Max.app.
8. Red-team pass: injection pages, lookalike hosts, hidden/frame tricks, snapshot/screenshot
   read-back, log/trail audit. Uninstall and entry delete also remove the helper's Keychain items.

## (h) Asking the owner for a secret (task 576, shipped)

`request_secret(label, reason, site, kind)` puts a private card in the chat on iPhone and Mac
together: key-round icon, a title naming the site that asked (so a request that came from page
content in a tainted chat still says who is asking), the reason as caption, a secure field that is
never pre-filled, Save to vault and Never mind. The run waits like an approval (same timeout, stop
and stop-all, the same card bannered over the full-screen browser viewer, an "Information needed"
caption under the name pill). The value goes from the app to the signed-save seam
(`engine/src/maxd/secret_requests/vault_seam.py`), proved like an approval allow, and nowhere else:
never the transcript, the model context, run events, logs or a push; the model gets only saved plus
the entry ref, or cancelled. After saving, the card shows the lock and "Saved to the vault on your
Mac". The real Keychain store call behind the seam is build tasks 2-3 above (tasks 309/310); until
they land the seam is `UnavailableSecretVault`, a save answers 503 `vault_unavailable`, and the card
stays pending for a cancel or the timeout. Wiring the helper means implementing `SecretVaultSeam`
over it where `UnavailableSecretVault` is constructed; nothing else changes.
