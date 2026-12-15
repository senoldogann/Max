"""The JavaScript for Automation each Mail call runs, built as pure text.

Every input travels as one JSON literal (ASCII-escaped, so no character
can end the literal or a line), never spliced into code, so a subject or
a query can never become a statement. Each script prints one JSON object
that ``maxd.mail.logic`` parses. No script ever sends: the draft script
saves the message into Drafts and stops there, and the test that reads
every script refuses a ``send`` command in any of them.

Mail is addressed by bundle id (``com.apple.mail``), never by name. The
reply sweep checks ``Mail.running()`` before each batched read, so an
owner who quits Mail mid-sweep never sees it relaunched.

Not verified without a Mac (review-522-r1): that ``close`` on a saved
hidden outgoing message closes its compose window and keeps the draft,
and that a batched ``allHeaders()`` returns one string per message.
"""

import json
from datetime import datetime

from maxd.json_types import JsonObject
from maxd.mail.refs import MailRef, MailScope

_PRELUDE = """
const Mail = Application('com.apple.mail');
function box(scope) {
  if (scope === 'sent') return Mail.sentMailbox;
  if (scope === 'drafts') return Mail.draftsMailbox;
  return Mail.inbox;
}
function iso(date) { return date ? date.toISOString() : null; }
function text(value) { return value === null || value === undefined ? '' : String(value); }
function header(all, name) {
  const out = [];
  let inside = false;
  for (const line of all.split(/\\r?\\n/)) {
    if (/^[ \\t]/.test(line)) { if (inside) out.push(line.trim()); continue; }
    inside = line.toLowerCase().startsWith(name + ':');
    if (inside) out.push(line.slice(name.length + 1).trim());
  }
  return out.join(' ');
}
"""

_SEARCH = """
function run() {
  const recent = input.since_ms === null
    ? null : {dateReceived: {_greaterThan: new Date(input.since_ms)}};
  const words = input.query === ''
    ? null : {_or: [{subject: {_contains: input.query}}, {sender: {_contains: input.query}}]};
  const parts = [recent, words].filter(part => part !== null);
  const messages = box(input.scope).messages;
  const found = parts.length === 0 ? messages
    : messages.whose(parts.length === 1 ? parts[0] : {_and: parts});
  const ids = found.messageId();
  const subjects = found.subject();
  const senders = found.sender();
  const dates = found.dateReceived();
  const read = found.readStatus();
  const rows = ids.map((id, i) => ({
    message_id: text(id), subject: text(subjects[i]), sender: text(senders[i]),
    received: iso(dates[i]), unread: !read[i]
  }));
  rows.sort((a, b) => text(b.received).localeCompare(text(a.received)));
  return JSON.stringify({messages: rows.slice(0, input.limit), total: rows.length});
}
"""

_READ = """
function run() {
  const found = box(input.scope).messages.whose({messageId: input.message_id});
  if (found.messageId().length === 0) return JSON.stringify({found: false});
  const message = found[0];
  return JSON.stringify({
    found: true,
    sender: text(message.sender()),
    to: message.toRecipients.address().map(text),
    cc: message.ccRecipients.address().map(text),
    subject: text(message.subject()),
    received: iso(message.dateReceived()),
    body: text(message.content()).slice(0, input.max_chars)
  });
}
"""

_DRAFT = """
function draftIds(subject) {
  return Mail.draftsMailbox.messages.whose({subject: subject}).messageId().map(text);
}
function newDraftId(subject, before) {
  // Only one new draft with this subject is surely ours; two (another
  // chat or the owner saving the same subject) record nothing.
  for (let attempt = 0; attempt < 10; attempt++) {
    const fresh = draftIds(subject).filter(id => id !== '' && !before.includes(id));
    if (fresh.length === 1) return fresh[0];
    if (fresh.length > 1) return null;
    delay(0.5);
  }
  return null;
}
function closeHidden(message) {
  // The hidden compose window would stay in Mail.outgoingMessages.
  try { message.close({saving: 'yes'}); } catch (error) {}
}
function compose() {
  if (input.reply_to !== null) {
    const original = box(input.reply_to.scope).messages
      .whose({messageId: input.reply_to.message_id});
    if (original.messageId().length === 0) return null;
    const reply = Mail.reply(original[0], {openingWindow: false, replyToAll: input.reply_all});
    reply.content = input.body;
    return reply;
  }
  const message = Mail.OutgoingMessage(
    {subject: input.subject, content: input.body, visible: false});
  Mail.outgoingMessages.push(message);
  input.to.forEach(address => message.toRecipients.push(Mail.ToRecipient({address: address})));
  input.cc.forEach(address => message.ccRecipients.push(Mail.CcRecipient({address: address})));
  return message;
}
function run() {
  const message = compose();
  if (message === null) return JSON.stringify({ok: false, reason: 'not_found'});
  const subject = text(message.subject());
  const before = draftIds(subject);
  message.save();
  const to = message.toRecipients.address().map(text);
  const id = newDraftId(subject, before);
  closeHidden(message);
  return JSON.stringify({ok: true, message_id: id, subject: subject, to: to});
}
"""

_REPLY_RECIPIENTS = """
function run() {
  const original = box(input.scope).messages.whose({messageId: input.message_id});
  if (original.messageId().length === 0) return JSON.stringify({found: false});
  const message = original[0];
  const headers = text(message.allHeaders());
  return JSON.stringify({
    found: true,
    sender: text(message.sender()),
    reply_to: header(headers, 'reply-to'),
    cc: message.ccRecipients.address().map(text)
  });
}
"""

_REPLIES = """
function run() {
  if (!Mail.running()) return JSON.stringify({running: false});
  const found = Mail.inbox.messages.whose({dateReceived: {
    _greaterThanEquals: new Date(input.since_ms), _lessThan: new Date(input.until_ms)
  }});
  // One Apple Event per field for every message, never one per message;
  // Mail is checked before each, so a Mail the owner quits stays quit.
  const fields = ['messageId', 'dateReceived', 'allHeaders', 'sender', 'subject'];
  const columns = {};
  for (const field of fields) {
    if (!Mail.running()) return JSON.stringify({running: false});
    columns[field] = found[field]();
  }
  const order = columns.messageId.map((_, i) => i).sort((a, b) =>
    text(iso(columns.dateReceived[b])).localeCompare(text(iso(columns.dateReceived[a]))));
  const rows = [];
  let matched = 0;
  for (const i of order) {
    const headers = text(columns.allHeaders[i]);
    if (!input.drafts.some(id => headers.includes(id))) continue;
    matched += 1;
    if (matched > input.limit) continue;
    rows.push({
      message_id: text(columns.messageId[i]),
      in_reply_to: header(headers, 'in-reply-to'),
      references: header(headers, 'references'),
      sender: text(columns.sender[i]),
      subject: text(columns.subject[i]),
      received: iso(columns.dateReceived[i])
    });
  }
  // The limit counts only messages that name a draft: other mail in a burst
  // cannot push a reply out of the window (review-522-r3, finding 3).
  return JSON.stringify({running: true, messages: rows, truncated: matched > input.limit});
}
"""


def _script(body: str, payload: JsonObject) -> str:
    literal = json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
    return f"const input = {literal};\n{_PRELUDE}{body}"


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def search_script(scope: MailScope, query: str, since: datetime | None, limit: int) -> str:
    return _script(
        _SEARCH,
        {
            "scope": scope,
            "query": query,
            "since_ms": _ms(since) if since is not None else None,
            "limit": limit,
        },
    )


def read_script(ref: MailRef, max_chars: int) -> str:
    return _script(
        _READ, {"scope": ref.scope, "message_id": ref.message_id, "max_chars": max_chars}
    )


def draft_script(
    *,
    to: tuple[str, ...],
    cc: tuple[str, ...],
    subject: str,
    body: str,
    reply_to: MailRef | None,
    reply_all: bool,
) -> str:
    return _script(
        _DRAFT,
        {
            "to": list(to),
            "cc": list(cc),
            "subject": subject,
            "body": body,
            "reply_to": (
                {"scope": reply_to.scope, "message_id": reply_to.message_id}
                if reply_to is not None
                else None
            ),
            "reply_all": reply_all,
        },
    )


def reply_recipients_script(ref: MailRef) -> str:
    return _script(_REPLY_RECIPIENTS, {"scope": ref.scope, "message_id": ref.message_id})


def replies_script(drafts: tuple[str, ...], since: datetime, until: datetime, limit: int) -> str:
    return _script(
        _REPLIES,
        {
            "drafts": list(drafts),
            "since_ms": _ms(since),
            "until_ms": _ms(until),
            "limit": limit,
        },
    )


#: Every script body, for the test that proves none of them can send.
SCRIPT_BODIES: tuple[str, ...] = (_PRELUDE, _SEARCH, _READ, _DRAFT, _REPLY_RECIPIENTS, _REPLIES)
