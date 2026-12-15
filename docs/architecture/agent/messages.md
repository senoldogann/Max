# Max architecture: agent and approvals: messages

Part of [Max architecture: agent and approvals](../agent.md).

- **Messages (task 611):** `messages_read` reads the newest iMessage chats (or one by its chat id) from
  `~/Library/Messages/chat.db`, opened read-only (`mode=ro`, so a code still in the write-ahead log is seen;
  `immutable=1` only when that open fails) with `query_only` on; a body kept only in `attributedBody` is decoded
  from its typedstream. Full Disk Access for MaxAgent is required and a missing grant is a typed refusal naming
  the pane, never a hang (macOS never prompts for it). Chat text is fenced in `<messages>` with a nonce like web
  content. `messages_send` takes a phone number, an ASCII email or a one-person chat id (lookalike letters,
  direction and zero-width characters, control characters in the text and group chats are refused before the
  gate), goes through the gate as `send`, and asks in every mode while the chat is tainted; until taint lands
  every chat counts as tainted, so every send asks. The card shows the recipient and the whole text, invisible
  characters as escapes like a shell command, in `command` rows, so every push and Mac notification for it is
  open-only. It sends through `osascript` with the recipient and text as arguments, never in the script
  source, and reads back only an error number.
  `one_time_code` needs the run's current tab on an http(s) page; with none it refuses. It returns only the
  newest code from the last ten minutes whose message names that page's host, or a domain that host sits under,
  as a whole token with Unicode-aware boundaries (so an IDN name never names its ASCII tail, and a
  user-content host under the same registrable domain gets nothing; the card names the full host), its sender and age — never the message —
  and refuses when the tab moved to another host while the card waited, or when different senders texted
  different codes for that host. `messages_read` and `one_time_code` ask in every mode until taint lands,
  and all three tools fall under Mac control, so its Block refuses them. Mail has no reader on main;
  `incoming_since` is the seam a Mail reader would fill. Contact names are a `NameLookup` seam that answers nothing until contact lookup
  (PR #514) lands. Both reads report to `maxd.agent.taint.note_untrusted_read`, a no-op until task 319. No
  message text reaches a log, a step, Activity or a diagnostics line; steps record `app_read`/`app_act` with
  no target; the stored tool digest keeps their names and outcomes only.
