# Max architecture: agent and approvals: vault

Part of [Max architecture: agent and approvals](../agent.md).

- **Vault:** production has no caller-verified helper transport yet. An ambient
  `MAX_VAULT_HELPER_PATH` cannot enable it; the vault fails closed without fallback or cached
  values. The engine's helper wire format is one JSON object per invocation over stdin/stdout (see
  `engine/src/maxd/vault/protocol.py`); values never appear in argv or in any log line.
  `vault_list` returns metadata for the current tab's top-level host only, and `fill_secret(ref, field)`
  fills a saved password in an isolated world (`Page.createIsolatedWorld`, world `max-fill`) in the
  element's own frame, which Python resolved and origin-checked first; the fill fails closed on any
  setup failure, with no main-world fallback. The entry's metadata is read before the gate, so a
  host mismatch refuses before the gate is asked, and the URL the gate judged travels into the fill
  (a page that moved on refuses as changed). One check — owner control, then the gate's live check —
  runs before the field is resolved and again immediately before the secret is sent, with no await
  in between. Card fields require a readable total. After isolated-world setup and before that
  final live check, Max rereads the merchant total and checks the page URL and field frame against
  the approval. A changed or unreadable payment refuses without dispatch. This compares what the
  page displays, not what the merchant will charge. The model never sees the value, its length or the account. A filled value and its
  encoded forms (WHATWG form encoding, `quote_plus`, JSON-escaped, matched case-insensitively;
  digits-only, spaced and dashed forms for card-like values only) are redacted out of every
  model-bound string for the rest of the run — one run only, so a later run can see an echo left
  behind, for example in a URL — password and card-field values are hidden in every page read,
  `desktop_look` screenshots of the visible Max Chrome window are not masked after a fill (their
  text is redacted, the image is not), maxd refuses to start with `DEBUG` containing `pw:`, a
  non-empty `PWDEBUG`, `DEBUGP` present or `NODE_OPTIONS` carrying `--inspect`, and Playwright
  tracing is never enabled. Each fill writes one
  `vault_fill` run event carrying the length only (see `docs/vault.md` section (b)).
  Browser and desktop actions release the input lock while the gate is deciding. They re-check the live target
  and stop if it changed; an action the classifier marks risky has to be sent on its own, in either mode.
  An entry lives in two stores (the Keychain item and the SQLite row), so every write and
  delete journals its intent in `vault_pending_ops` before the helper is called and clears
  it in the transaction that settles the row; at startup, before runs resume, the engine
  replays only that journaled intent (a staged item with no row is taken back, a journaled
  delete finishes). Nothing is inferred from the helper's account list, and a row whose
  item is missing without a journaled delete stays fail-closed for the owner to see
  (task 427).
