"""Apple Mail through a script runner: search, read and save a draft.

The only module that runs a Mail script. Every method blocks (Mail may
launch, or show the Automation prompt once), so the tools call it in a
thread under a deadline. A failed run becomes ``MailError`` with fixed
text chosen by the error number alone.
"""

from datetime import datetime

from maxd.mail.logic import (
    MailMessage,
    ReplyRecipients,
    ReplyScan,
    SavedDraft,
    SearchResult,
    parse_draft,
    parse_read,
    parse_replies,
    parse_reply_recipients,
    parse_search,
    script_error,
)
from maxd.mail.refs import MailRef, MailScope
from maxd.mail.runner import Osascript, ScriptFailed, ScriptRunner
from maxd.mail.scripts import (
    draft_script,
    read_script,
    replies_script,
    reply_recipients_script,
    search_script,
)

#: How long one script may run before its child is killed.
SCRIPT_TIMEOUT_SECONDS = 60.0
#: The most body characters a read brings back from Mail.
READ_MAX_CHARS = 60_000
#: The most new inbox messages one reply sweep looks at.
REPLY_SCAN_LIMIT = 200


class AppleMail:
    def __init__(self, runner: ScriptRunner) -> None:
        self._runner = runner

    @classmethod
    def on_this_mac(cls) -> "AppleMail":
        return cls(Osascript())

    def _run(self, script: str) -> str:
        try:
            return self._runner.run(script, SCRIPT_TIMEOUT_SECONDS)
        except ScriptFailed as failed:
            raise script_error(failed.number) from None

    def search(
        self, scope: MailScope, query: str, since: datetime | None, limit: int
    ) -> SearchResult:
        return parse_search(self._run(search_script(scope, query, since, limit)), scope)

    def read(self, ref: MailRef) -> MailMessage | None:
        return parse_read(self._run(read_script(ref, READ_MAX_CHARS)))

    def draft(
        self,
        *,
        to: tuple[str, ...],
        cc: tuple[str, ...],
        subject: str,
        body: str,
        reply_to: MailRef | None,
        reply_all: bool,
    ) -> SavedDraft | None:
        script = draft_script(
            to=to, cc=cc, subject=subject, body=body, reply_to=reply_to, reply_all=reply_all
        )
        return parse_draft(self._run(script))

    def reply_recipients(self, ref: MailRef) -> ReplyRecipients | None:
        """The original's sender, Reply-To and Cc for a reply draft card."""
        return parse_reply_recipients(self._run(reply_recipients_script(ref)))

    def replies(
        self, drafts: tuple[str, ...], since: datetime, until: datetime
    ) -> ReplyScan | None:
        """Inbox messages in the window that name a draft; ``None`` when Mail is closed."""
        return parse_replies(self._run(replies_script(drafts, since, until, REPLY_SCAN_LIMIT)))
