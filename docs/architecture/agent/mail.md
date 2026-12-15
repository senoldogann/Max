# Max architecture: agent and approvals: Apple Mail

Part of [Max architecture: agent and approvals](../agent.md).

- **Apple Mail (task 612):** `mail_search` (inbox, sent or drafts, by subject or sender, newest
  first), `mail_read` (one message by the opaque ref a search returned; the ref's sender and subject,
  shown on the read card, are signed with a per-process key, and a forged or older ref shows only
  the Message-ID) and `mail_draft` (a new
  mail, or a reply to a ref) run JavaScript for Automation through `osascript`, the script on
  stdin and every input one JSON literal, so no word of a mail is in argv or spliced into code.
  All three are Mac control in the policy, and until conversation taint (task 319) lands each
  call asks in every mode, Full Auto included (a Block refuses; the card is the Mail app's). A
  draft card's body is in `command` rows, so its push and Mac notification are open-only.
  Reads come back in a nonce `mail` fence, which the base prompt names with the other fences. A
  draft is saved into the owner's own Drafts and stops there: no tool, script or argument can
  send, and the reply shows a `mail_draft` card the apps open in Mail (`message://<Message-ID>`)
  to edit and send. The draft's Message-ID is kept only when exactly one new draft with its
  subject appeared, and the hidden compose window is closed after the save. The draft's
  Message-ID, chat and run are stored (`mail_drafts`, no address, subject or body); a sweep every
  five minutes, only while a draft from the last 30 days exists and only while Mail is already
  running, posts a reply that names a draft in In-Reply-To or References into the drafting chat
  once, as an assistant message with a `mail_reply` card. The message text is fixed words; the
  reply's sender and subject live only on the card. The sweep starts one hour before its
  persisted mark (`mail_reply_mark`; the oldest pending draft when there is none), pages forward in
  6-hour windows (lower bound inclusive, upper exclusive), splits a window that held more than one
  batch and scans its older half first, and advances the mark only after a window's replies are
  delivered. It reads in batched Apple Events and checks that Mail still runs before each. It is skipped while Mac control is Blocked
  in any mode or the policy is unreadable, while the scheduler hold is on and while Stop
  everything runs; a Stop everything or shutdown during a sweep stops it before the Mail call and
  before each chat write. A Mail tool's history digest is a fixed line ("read one mail"), so no
  mail text is kept in `tool_digest` or the history summary. Errors are fixed words chosen by
  osascript's error number; no mail text reaches a log, a step or diagnostics. Gmail and Outlook
  stay with task 247.
