Verdict: LAND AFTER FIXES
Head: 631fa25963ced465652407d57a87ef23e9366277 (origin/fix/pr-522-main2)

## Merge

`fix/pr-522-main2` is 2a96220e with origin/main (bad44293) merged in. Commit 631fa259 is pushed to the mirror.

- Conflicts:
  - `store/migrations.py`: main's skills entry (31) and memory_changes entry (32) come first. Mail is now
    entry 33, and its comment names task 612, not the number. The schema fixture says `user_version 33`.
  - `agent/prompt.py`: the `<mail>` fence sentence is kept, plus main's soul-revision and `memory_edit`
    lines.
  - `api/app.py`: both sets of imports are kept.
  - `approvals/presentation.py`: the mail cases are kept, plus main's `memory_edit`.
  - `tests/unit/test_prompt.py`: main's `memory_edit` assertion is kept, plus our `<mail>` assertions.
- `sh engine/scripts/finish_merge.sh` regenerated openapi.json, the prompt surface and the schema fixture.
- The merge broke two tests, now fixed:
  - `test_taint_sources`: main added `memory_edit`, which was in neither registry set. It is now in
    `OWN_TEXT_TOOLS`, next to `memory_write`/`memory_append`, because the result is the owner's own memory.
  - `test_the_split_files_are_under_the_line_limit`: `agent/prompt.py` was 404 lines. Main's shorter
    module docstring is back and two helper docstrings are one line each, which brings it to 399. The
    prompt text did not change, and the regenerated surface is identical.
- Checks: `ruff check` passed. `ruff format --check` passed (925 files). `basedpyright` reported 0 errors.
- Suite: `uv run pytest -m 'not mac and not live and not perf'` gave **4513 passed, 3 skipped, 41 deselected,
  39 subtests passed** (400 s). Before the two fixes above: 2 failed, 4511 passed.

## Round-1 findings on the merged head

| r1 | State | Evidence |
|----|-------|----------|
| 1 Full Auto reads mail with no card | Fixed | `MAIL_TOOLS` is in `always_asks` (gate_categories.py:31,182). A Block still refuses. `test_every_mail_call_asks_even_in_full_auto` covers both modes. Checked other paths: scheduled runs use the same registry and gate, so a card opens and waits. The CLI is limited to `--tools` WebSearch/ToolSearch with `--setting-sources ""` and `--strict-mcp-config`, so it has no Bash, no Task sub-agents and no user hooks that could reach osascript or Mail outside the gate. `shell_run` with osascript always asks. **Gap:** see new finding 2 (desktop tools on Mail.app). |
| 2 Reply notice unfenced in history | Fixed | Notice text and fallback are the fixed `MAIL_REPLY_TEXT`. Sender and subject appear only in card fields. `mail_reply` is listed in `UNTRUSTED_ITEM_TYPES`. |
| 3 `<mail>` missing from prompt | Fixed | The fence sentence names `<mail>` and the nonce rule. A test covers it. |
| 4 Sweep ignores policy and hold | Fixed | `SweepGuard`: Block (or invalid) in any mode, an unreadable policy, the scheduler hold, a Stop everything in progress and a stop-count change all skip or cut short the sweep. Every read fails closed. Nit 5 below. |
| 5 `TAINT_SOURCES` hook not real | Fixed | There is one registry, `agent/taint_sources.py`. A test fails when a served tool is in neither set, and it caught `memory_edit` in this merge. |
| 6 Draft id by subject | Fixed | `fresh.length === 1`, else null. |
| 7 Newline forges a result line | Fixed | `_flat` is applied to sender, subject, To and Cc in both formats. The body stays inside the fence, and `</mail` is escaped. |
| 8 Busy inbox, cost | Mostly fixed | Fields are fetched in batches, sorted newest first, and the window starts one hour before the last sweep. The last sweep time is kept in memory only, see new finding 4. |
| 9 Relaunch after quit | Fixed (needs a Mac) | `Application('com.apple.mail')`, and `running()` is checked before each batched field. |
| 10 Sweep outlives shutdown | Fixed | A `threading.Event` is set in `run_forever`'s `finally` and checked before the Mail call and before each deliver. |
| 11 Mail text in digests | Fixed | `_FIXED_DIGESTS` gives fixed lines with no arguments or results. Diagnostics lines are structural (tool, category, reason), and tool steps carry the target "Mail" only. |
| 12 Nits | Fixed | The delete-order test has mail rows. `closeHidden` saves and closes the hidden message (close semantics still need checking on a Mac). |

Injection re-check: inputs still go through one `json.dumps(ensure_ascii=True)` literal. There is no `send`,
`run script`, `doShellScript` or `eval`. Values reach `whose()` only as values. `closeHidden` adds no new
input path. Recipients, subject, body, query and the mailbox (a `Literal` scope) cannot become code. There
are **no attachment paths**: no Mail tool takes or returns a file, so that surface does not exist.

## Findings

### 1. Medium: the mail approval cards show nothing the owner is approving
`engine/src/maxd/agent/tools/mail.py:270`, `engine/src/maxd/approvals/presentation.py:323-326`.

Since every Mail call now asks, the card is the consent, but `_refusal` builds
`ToolTarget("", action, app_bundle_id=MAIL_BUNDLE_ID)` with no arguments. Reviewer probe
(`/tmp/rv522r2/test_zz_reviewer_probe.py`, Full Auto) for
`mail_draft(to=["evil@attacker.example"], subject="SUBJ‮TXET", body="SECRETBODY​")`:

- The card is `Mac control: "draft", bundle id "com.apple.mail"` with the rows App / Action / Category.
  It has no recipients, no subject, no body and no reply-all flag.
- A `mail_search` for "password reset" shows no query, mailbox or days.
- A `mail_read` card does not say which message.

A page-injected "search my mail for password reset" therefore looks identical to the owner's own
request, and a draft to an attacker's address is approved blind.

Smallest fix:
- Pass the validated arguments into the target.
- Add a `_mail` presentation with these rows:
  - draft: To, Cc, Subject and Body in full, Reply to (the ref's Message-ID) and Reply all.
  - search: Mailbox, Query, Days.
  - read: Mailbox, Message-ID.
- Render each row with `visible_command`-style escaping, not `clean_label`, so newlines, zero-width and
  bidi characters are visible and nothing collapses.
- Add tests asserting on the rows.

### 2. Medium (pre-existing, undermines r1 #1): `desktop_look`/`desktop_act` on Mail.app need no card in Full Auto
`engine/src/maxd/agent/tools/gate_categories.py:182`. `tests/unit/mail/test_mail_gate.py:90` even asserts
`not always_asks("desktop_look", mail target)`.

Probe: `gate.check(run, "desktop_look", ToolTarget("", "look", app_bundle_id="com.apple.mail"))` in Full
Auto with the default policy is allowed with no card. The r1 scenario (a page tells Max to read the
inbox, then exfiltrate through web tools) still works: open Mail and look at the screen.

Smallest fix: `always_asks` also returns True for `desktop_look`/`desktop_act` whose bundle id, casefolded,
is `com.apple.mail`. Flip the test's last assertion. If the owner prefers to leave screen reads of Mail
under Mac control, say so in hands.md, so the docs do not claim mail always asks.

### 3. Low: recipients and stranger fields accept invisible and bidi characters, and the cards show them raw
`engine/src/maxd/agent/tools/mail.py:51` (`_ADDRESS`), `rich_items.py:287` (`_bounded`), `MailCardBlock.swift:23,28`.

`_Draft` accepts `boss@corp‮moc.live.example`, `a​@b.example` and `a@b.ex­ample` (probe).
`_bounded` only collapses whitespace, so a U+202E in a draft recipient, or in a reply's sender or subject,
reorders what the SwiftUI card shows.

Smallest fix:
- Reject addresses with any Unicode category C character (or require printable ASCII / IDNA).
- In `mail_draft_item` and `mail_reply_item`, drop or escape category Cf in subject, sender and recipients.

### 4. Low (plausible, needs a Mac): the first sweep after every engine start can time out forever
`engine/src/maxd/mail/replies.py:127,166`.

`_last_sweep` is kept in memory only. After a restart, the first window is the oldest pending draft, up to
30 days back. `_REPLIES` then fetches `allHeaders` for every inbox message in that window in one Apple
Event. On a large inbox this can exceed the 90 s sweep and the runner timeouts. `_last_sweep` is set only
on success, so every 5 minutes the same oversized batch runs again and never advances. Replies are never
delivered, and Mail is loaded every 5 minutes.

Smallest fix: persist the last sweep time (one row or a settings key). Alternatively, sweep the
first window in day-sized chunks, advancing `_last_sweep` after each chunk.

### 5. Nit: a Block or hold that lands mid-sweep is not re-read before each deliver
`engine/src/maxd/mail/replies.py:137`.

`_cut_short` checks only shutdown and the stop count. Add `self._guard.blocked() or self._guard.held()`
there. Both are one local read each, and replies arrive rarely.

## Not verified
- JXA behaviour on a real Mac: `close({saving:'yes'})` on a hidden saved message, batched `allHeaders()`,
  `running()` between batched events, and Message-ID stability across draft edits. I could not run
  osascript on Linux.
- Reviewer probes: `/tmp/rv522r2/test_zz_reviewer_probe.py` (not committed). All three fail on the head,
  which confirms findings 1 and 2.

LAND AFTER FIXES — head 631fa25963ced465652407d57a87ef23e9366277 — suite 4513 passed, 3 skipped, 0 failed
