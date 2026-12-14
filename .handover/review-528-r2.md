# Review of PR #528 (task 611): iMessage tools, round 2 (security re-check)

Reviewed: `fix/pr-528` at `2d998a4d`, which already merges main `bad44293`. I worked in a throwaway worktree
(`/tmp/rv528`) and committed nothing.

The attack tests are in `/w/reports/review-528-r2-attacks.py`: **62 tests, all pass on 2d998a4d.**

- `test_safe_*` tests check that the r1 findings are fixed. They rerun the r1 attacks, ported to the new API.
- `test_hole_*` tests assert behaviour that is still unsafe on this head.

## Verdict: LAND AFTER FIXES

Every r1 High and Medium is fixed, and the lead's decisions are followed. Round 2 found two new gaps, both
Medium. Each one breaks a specific lead decision, and each has a fix of a few lines:

- **N1:** the `one_time_code` domain match is not "a whole token" when the message has non-ASCII letters.
- **N2:** the card does not escape every invisible character.

## r1 findings on 2d998a4d

| r1 | Status | Evidence |
|---|---|---|
| H1 card shows excerpt, cleaned | **Fixed** | Full text, `visible_command` escapes, 280-char `command` rows. Survives store/read-back. The worst case (2,000 plane-16 chars → 8-char escapes) is 58 + 4 = 62 rows, which fits the 64-row read-back. The apps render rows in order with `lineLimit(nil)`, scrollable (`ApprovalDetailsView.swift`). |
| H2 Allow from notification | **Fixed** | `command` rows → `APPROVAL_OPEN` and open-only on the Mac (`has_command_row`). |
| H3 lookalike / attacker hosts | **Fixed** | `code.xyz`, `verification.app`, `your.app`, `mybank.io/.app`, `22000.xyz`, `evil.github.io`, `mybank.com.evil.com`, `evil-mybank.com` and a punycode lookalike all get nothing. A multi-label suffix (`co.uk`) works; a bare suffix gives `None`. Uppercase hosts, a trailing dot, and a domain inside a URL in the message are all handled. See N1 and N3 for what is left. |
| H4 fails open | **Fixed** | No tab, a non-http(s) page, a `BrowserDriverError`, an IP, `[::1]` or `localhost` → refused before the gate. |
| M1 reads leave without a card | **Fixed per lead** | All three tools pass through `always_asks` (`taint.asks_until_taint`), Full Auto included. The decision path was checked: `primary` is never `None` for them (`desktop_control`/`send`). |
| M2 recipients | **Fixed** | Printable ASCII only. Homoglyph, bidi and zero-width recipients are refused, and so are tabs, NUL, `;+;` group ids, `;-;chat…` ids whose handle is not a phone or email, and trailing `;x`. Plus-tagged emails and phones with spaces, parentheses or dashes work and are normalised. The card's "To" equals the value that is sent. |
| M3 NUL → ValueError | **Fixed** | Cc characters except `\n` and `\t` are refused before the gate. Tested: the gate is never called. |
| M4 400 lines | **Fixed** | The largest touched file is `prompt.py` at 399 lines; `approval_gate.py` is untouched. The only function over 60 lines is `main._run_claude` (94), which is the same length on main and was not grown. |
| L2 digest | **Fixed** | The three tools are stored as `name -> done/error (withheld)`. |
| L3, L5 | Accepted by the lead | `describe_codes` never echoes the message text. |
| L4 | **Fixed** | `desktop_control` Block refuses all three tools with no card. |

## New findings

### N1 (Medium). A domain token starts in the middle of a non-ASCII word
**Where:** `engine/src/maxd/messages/codes.py:40` (`_DOMAIN_TOKEN`) and `names_domain`.

`[a-z0-9](?:[a-z0-9.\-]*[a-z0-9])?` has no left boundary against non-ASCII letters. So when a genuine
message names an IDN domain, it also "names" the ASCII tail after the last non-ASCII letter, and that tail is
often registrable by anyone. Confirmed cases (`test_hole_idn_domain_in_message_matches_its_ascii_tail`):

| Message (from the real service) | Domain that gets the code |
|---|---|
| `Doğrulama kodunuz 482913. @şirket.com.tr #482913` | `irket.com.tr` |
| `… login.münchenbank.de` | `nchenbank.de` |
| `… bänk.com` | `nk.com` |
| `… giriş.örnekbank.com` | `rnekbank.com` |

**Scenario:** a phishing page on `irket.com.tr` asks for the code. The card says "irket.com.tr", which looks
plausible next to "şirket". The owner allows it, and the real code is returned.

- This matters most for Turkish and German services, and the keyword list is already bilingual.
- An underscore also acts as a boundary (`ref_mybank.com` names `mybank.com`). That one is harmless, because
  only the attacker's own text can do it (L5).

**Smallest fix:**
- Anchor the token: `(?<![\w.\-])[a-z0-9](?:[a-z0-9.\-]*[a-z0-9])?(?![\w\-])`. Python's `\w` is Unicode, so a
  non-ASCII letter next to the token kills it.
- Optionally also convert each Unicode domain token to IDNA, so the real `xn--…` page matches its own message.
  Today it never does, which is a false negative and only a nit.
- Add the four cases above as regression tests.

### N2 (Medium). Variation selectors and other default-ignorable characters reach the recipient unescaped
**Where:** `engine/src/maxd/approvals/summary.py:44` (`visible_command` escapes only the `C*` categories and
whitespace) and `engine/src/maxd/messages/logic.py:130` (`text_refusal` refuses only `Cc`).

The following are Mn, Lo or So, not C, so the card shows them raw and invisible:

- U+E0100–E01EF and U+FE00–FE0F (variation selectors);
- U+034F (CGJ), U+180B–180F, U+115F/U+1160, U+3164 and U+FFA0 (Hangul fillers).

**Scenario:** an injected instruction makes the model send "On my way!" plus about 1,990 variation selectors,
one byte each, encoding a code or chat text. This is the known "emoji smuggling" technique.

- The card shows exactly "On my way!" (`test_hole_variation_selectors_carry_an_invisible_payload`).
- The recipient's device gets a payload that decodes back to the data.
- Exfiltration still needs a recipient the attacker can read. That is plausible when the owner replies to a
  stranger, for example a marketplace buyer whose text carried the injection.

This breaks the lead decision "the card shows the full text with invisible characters escaped". The shell
card shares the same helper, so the gap is older there, but this PR is what sends the text to another person.

**Smallest fix:** in `visible_command`, also escape Default_Ignorable_Code_Point characters that are not C:
U+034F, U+115F–1160, U+17B4–17B5, U+180B–180F, U+3164, U+FE00–FE0F, U+FFA0 and U+E0100–E01EF. Alternatively,
refuse U+E0100–E01EF in `text_refusal` (they have no use in chat) and escape the rest. Emoji then read as
`❤️` on the card, the same way ZWJ already does. Add a test that the card has no invisible code point left.

### N3 (Low). The match and the card use the registrable domain, so user-content hosts under a first-party domain qualify
**Where:** `codes.py` `registrable_domain` + `names_domain`; `messages.py:178` (the card target is `domain`).

The PSL private section covers `github.io`, `vercel.app` and similar hosts, but not first-party hosts that
serve user content under the main domain. Examples: `sites.google.com` and `docs.google.com` →
`google.com`; `x.glitch.me` → `glitch.me`; `*.github.dev` → `github.dev`.

**Scenario:** a WebOTP-style text bound to `@accounts.google.com` is handed to an attacker's Google Sites or
Forms page, and the card shows only "google.com"
(`test_hole_user_content_host_shares_the_registrable_domain`, `test_card_target_is_registrable_domain_not_host`).
Browser WebOTP binds the exact origin.

**Smallest fix:**
- Match only when the page host equals a host the message names, or is a subdomain of one. So
  `@accounts.google.com` gives nothing to `sites.google.com`, while `@mybank.com` still serves
  `login.mybank.com`. Keep the registrable-domain check as a floor.
- Put the full page host on the card.

### N4 (Low / nit). The `one_time_code` and `messages_read` cards and pushes are generic
The card reads `Action: one_time_code`, `Control: google.com`, `Category: Mac control`. The push reads
`Mac control: "one_time_code", name "google.com"`, and it is actionable from the notification. That is fine
for a read whose only input is the domain, but the wording is raw. A dedicated presentation ("Read a code
from Messages for <host>") would also carry N3's full host.

## Residuals (no action requested)

- **TOCTOU.**
  - The re-check after approval refuses when the tab moved while the card waited
    (`test_safe_tab_moved_while_the_card_waited`).
  - Between that re-check and the return (a read of up to 20 s) there is no third check.
  - More fundamentally, once the code is in the model's context, nothing binds it to the page it gets typed
    into, and `web_fetch` or browser navigation in Full Auto can carry it off without a card. This is the
    accepted "until taint lands" residual. The always-ask on `one_time_code` is the owner's control point.
- **Row split.**
  - A 280-character boundary can fall inside an escape (`\u20` | `2e`) or between regional-indicator halves.
    Both halves stay visible, so nothing can be hidden this way.
  - The rows keep their order through the JSON array and the apps' `ForEach(enumerated)`.
  - The escape format is ambiguous for code points above U+FFFF (`1` = U+E0041), and a literal
    backslash in the text looks like an escape. Either way, the owner sees something unusual. Nit.
- **Run paths.**
  - Full Auto, scheduled runs and sub-agents all reach these tools through the same MCP registry and
    `ApprovalGate`. Sub-agents only exist if a built-in is named in `--tools`.
  - Hooks do not run: `--setting-sources ""` and `--strict-mcp-config`.
  - A scheduled run's card waits for the owner like any other. Mac-control Block refuses all three tools.

## tool_wiring.py

- `tool_registry` and `shell_tools_on_this_mac` were moved out of `main.py` as they were. The only addition is
  `.combined(MessagesTools.on_this_mac(gate, BrowserPageHost(browser)).registry())`, and the order is kept.
- The committed prompt surface changes only by `tool-messages_read/send/one_time_code.txt` plus the prompt
  files. Every other `tool-*.txt` is unchanged, so no tool was lost.
- `main._run_claude` still builds one `_shell_tools(...)`, the aliased import, and passes it in, so the existing
  `monkeypatch(main, "_shell_tools")` test still governs the daemon path.

## publicsuffixlist dependency

- **Version:** `publicsuffixlist 1.1.2.20261214`, MPL-2.0, ko-zu/psl, from PyPI. It is hash-pinned in
  `uv.lock`, both sdist and wheel.
- **Offline:** the list ships as `public_suffix_list.dat` inside the wheel, and `PublicSuffixList()` reads
  only that file. `update.py` (which needs the `requests` extra) is never imported, so no network is used at
  runtime, which suits the offline Mac install from the lock. The parsed list is `@cache`d.
- **`accept_unknown=True`:** an unknown TLD counts as a suffix, so `mybank.newtld` → `mybank.newtld`. That is fine.
- **Update path (Low):**
  - The list only moves when someone runs `uv lock --upgrade-package publicsuffixlist`.
  - The pin is `>=1.0` and nothing schedules that upgrade, so the snapshot ages. A stale list fails toward
    N3-style over-matching for new shared hosts.
  - Suggest a note in `docs/architecture/agent.md`, or a periodic lock bump.
  - The pinned build was uploaded about 3 hours before the lock was made (2026-12-14 18:57Z), so an older
    release would carry slightly less supply-chain risk. This is a nit.

## Tooling

- `ruff check src tests`: clean on the branch. The only errors came from my uncommitted attack file.
- Line counts: every touched file is under 400 lines.

## Full suite

Run on the head in a clean worktree. My attack file was copied in after collection had finished, so it is
not counted.

`uv run pytest -q -p no:cacheprovider -m 'not mac and not live and not perf'`: **4566 passed, 3 skipped,
41 deselected, 0 failed** (409 s, 39 subtests passed). The `openapi` removal check passes too, because the
branch is current with main.

The r2 attack file passes on its own: 62 passed.

LAND AFTER FIXES (N1, N2), head 2d998a4d64b6eb8a3affaa57a13b8a82d7b67831, suite 4566 passed / 3 skipped / 0 failed
