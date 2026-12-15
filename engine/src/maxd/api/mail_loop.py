"""The Mail reply sweep as a background loop of the engine (task 612).

Split from :mod:`maxd.api.app` at the merge of main (the 400-line limit).
"""

import sys
from datetime import UTC, datetime

from maxd.agent.tools.mcp_server import LocalMcp
from maxd.api.lifespan import BackgroundLoop
from maxd.api.run_launch import RunLauncher
from maxd.mail.adapter import AppleMail
from maxd.mail.guard import sweep_guard
from maxd.mail.replies import MailReplyWatch
from maxd.settings import Settings
from maxd.store.mail_drafts import MailDraftStore


def background_loops(
    settings: Settings, mcp: LocalMcp | None, launcher: RunLauncher
) -> tuple[BackgroundLoop, ...]:
    """The loops beside the scheduler: the Mail reply sweep (task 612).

    Only a run with Max's tools can save a Mail draft, and only a Mac
    has Mail, so the sweep runs only there, under the policy, the
    scheduler hold and Stop everything (``sweep_guard``).
    """
    if mcp is None or sys.platform != "darwin":
        return ()
    watch = MailReplyWatch(
        MailDraftStore(settings.database_path),
        AppleMail.on_this_mac(),
        lambda: datetime.now(UTC),
        sweep_guard(settings.database_path, launcher.stopping, lambda: launcher.stops.started),
    )
    return (("mail-reply-sweep", watch.run_forever),)
