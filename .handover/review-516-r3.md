Verdict: LAND AFTER FIXES — required: merge main again (the code itself is fine)
Head: d47ffeb1 (origin/review/pr-516-r3; fixes in 62baff06, then a merge of main at bb4d538b)

The code is ready to land. All three r2 findings are fixed, and each fix has a test that fails without it.
The merge of main at bb4d538b added no new problem. Since that merge, main has moved on (#475 browser teach,
#491 run resume and a shell-command tool target), so the branch no longer merges cleanly. Its own OpenAPI
check now fails against origin/main. That makes one more merge of main necessary before landing.

## r2 findings: status (each fix reverted locally to see its test fail, then restored)

1. NODE_OPTIONS mid-token quotes: fixed. debug_guard.py:110-118 judges each token with every `"`, `'` and `\`
   removed. Reverting debug_guard.py makes test_vault_guards.py::test_node_options_inspect_with_mid_token_quotes_refuses
   fail. Soundness argument: Node removes only some of the `"` and `\` characters (by its escape rules) and
   splits only on ' '. Python removes every `"`, `'` and `\` and splits on all whitespace. So any token Node
   reads as starting with `--inspect` also starts with it after Python's removal. Nothing gets through. The
   mismatches all err toward refusing (for example `--insp\ect` outside quotes, or tab separators).
2. Screenshot host fails open: fixed. run_context.py:98-127 now takes the URL and compares
   urlsplit(url).hostname, normalized the same way the fill records it. The fill's host is the entry host,
   and origin_refusal requires it to equal the URL's hostname exactly, so both sides match. browser.py:412
   and browser_files.py:272 pass the URL. Reverting the three files makes
   test_vault_screenshots.py::test_a_host_the_idna_codec_rejects_still_refuses_screenshots fail (64-char label).
   A URL with no host after a fill (about:blank, data:, file:, bad IPv6) is refused, which fails closed.
3. Secret-word forms: fixed. Reverting secret_fields.py fails 7 of the 9 new cases in
   test_secret_word_inside_a_longer_word_is_refused (the other 2 passed before the fix as well).

### Can the plural-next-to-a-search-word exception be abused?
No new capability. The exception only applies to the accessible name. Fields with type=password or
autocomplete current-password/new-password are refused before the name is read: "Search passwords" with
type=password is secret (verified). The singular "password" stays secret next to a search word ("Search password",
"Find my password" → True). The name comes from the page anyway. A hostile page can already label a plain-text
password field "Notes" and pass the name rule, so a search word gives it nothing extra. The only effect is
false negatives on honest pages (finding 2).

## Findings

1. Required before landing (process, not a code bug): the branch is stale against origin/main.
   - `uv run pytest -m 'not mac and not live and not perf'` → 1 failed, 3935 passed, 3 skipped.
     The failure is tests/integration/test_openapi.py::test_committed_schema_removals_are_accepted: "removed path
     /v1/browser-teach/*", "removed schema TeachSaveBody/TeachState". This is not a removal by the branch.
     Main added these in 6e1754f2 (#475) after this branch's merge, and the test compares against origin/main.
   - A trial merge of origin/main (`--no-commit`, aborted afterwards) conflicts in gate.py, presentation.py and
     summary.py. All three are fill-card files. At summary.py target_details, main adds `command`/`cwd` in the
     same place as the branch's `fill_entry_label`/`fill_username`/`fill_field_ref`. At gate.py, main's new
     ToolTarget fields meet the `fill_secret` classmethod.
   - Fix: merge main, keep both sides, run `sh engine/scripts/finish_merge.sh` (regenerates openapi.json, live
     schema, prompt surface). Then re-run test_approval_presentation/summary/wire and test_vault_*. After the
     merge, check that the fill summary still comes only from _redacted_details, and that `command` stays ""
     for a fill.

2. Nit — engine/src/maxd/browser/driver/secret_fields.py:134,143-156 — the search exception looks at the whole
   name. Any search word anywhere in the name drops a plural: "Passwords (find yours)", "Filter by passwords",
   "Ara passwords" and "searchPasswords" are all False (verified). Typing into such a plain-text field is
   not refused, and its value is not hidden in views. Honest pages rarely name a real password field this
   way, and hostile pages control the name anyway, so the impact is low. Smallest fix: apply the exception
   only to a search field (role searchbox or input type=search), or only when the search word comes right
   before the plural. Add the cases above.

3. Nit — secret_fields.py:136 — `_SECRET_WORD_FORMS` allows a prefix but no glued suffix, so "passwordconfirm"
   and "passwordagain" are False. "passwordConfirm" and "password_confirm" are True. Fix: allow
   `[a-z]*` after the password word but exclude "less" ("passwordless" must stay text). Add cases.

4. Nit (test coverage) — engine/src/maxd/agent/run_context.py:111-118 — the fail-closed branch (no readable
   host after a fill → refuse) has no test. With it replaced by `if False:`, all 120 screenshot/check/activity
   tests still pass. Add a test: fill on shop.example, then browser_screenshot/browser_check on about:blank →
   refused, crop dropped.

## Merge of main at bb4d538b (gate.py ToolTarget)
fill_entry_label, fill_username and fill_field_ref sit next to main's downloaded_from as keyword-only
defaults. ToolTarget.fill_secret passes them by keyword, so the field order makes no difference.
presentation_from_stored round-trips fill_* (the existing test passes). The upload card test from #455
passes beside the fill card test.

## Checks
- Targeted (test_secret_fields, test_vault_guards, test_vault_screenshots): 79 passed.
- Full suite: 1 failed (finding 1), 3935 passed. No live CLI failures in this run.
- ruff check: clean. ruff format --check: 836 files formatted. basedpyright: 0 errors, 0 warnings.
- File sizes: secret_fields.py 196, run_context.py 174, gate.py 95 lines.
