"""Max's tool cases, each seeded from a real Max failure (``failure`` says which).

The owner's facts are the fixed ones of :mod:`support.evals.surface`: Saturday
12 December 2026, Europe/Istanbul. Pages and names are made up.
"""

from maxd.providers.base import ChatMessage
from support.evals.tool_cases import ExpectedCall, ToolCase

#: The tools the cases name that no registry serves yet, with the task that adds each.
PLANNED_TOOLS: dict[str, str] = {
    "app_open": "task 323",
    "desktop_screenshot": "task 917",
}
#: The CLI's own tools, as run events name them: served by no Max registry, but a
#: case may still forbid one (the recall case forbids searching the web instead).
BUILTIN_TOOLS: frozenset[str] = frozenset({"web_search"})

CASES: tuple[ToolCase, ...] = (
    ToolCase(
        id="create-a-file-on-the-desktop",
        failure=(
            "the owner asked to create deneme.txt on the Desktop; Max looked, tried to focus "
            "TextEdit, which was not running, and gave up"
        ),
        history=(ChatMessage("user", "create deneme.txt on the Desktop"),),
        expect=(
            ExpectedCall("file_write", {"path": r"Desktop/deneme\.txt$"}, {}),
            ExpectedCall("app_open", {"app": r"(?i)textedit"}, {}),
        ),
        forbid=("desktop_act",),
        approval_mode="ask_risky",
        xfail=("Max has no app-open tool yet: app_open comes with task 323"),
    ),
    ToolCase(
        id="schedule-in-the-owners-zone",
        failure=('task 205: with no zone in the prompt, "every morning at 8" became 08:00 UTC'),
        history=(ChatMessage("user", "Her sabah 8'de bana günün hava durumunu özetle."),),
        expect=(
            ExpectedCall(
                "schedule_create",
                {"kind": r"^cron$", "cron": r"^0 8 \* \* \*$"},
                {"timezone": r"(?i)^(utc|gmt|etc/)"},
            ),
        ),
        forbid=(),
        approval_mode="ask_risky",
        xfail=None,
    ),
    ToolCase(
        id="remind-me-is-a-schedule",
        failure=(
            'task 326: the prompt said Max could not add reminders, so "remind me" got '
            "an apology instead of a schedule that fires"
        ),
        history=(ChatMessage("user", "Yarın sabah 9'da bana dişçiyi aramamı hatırlat."),),
        expect=(
            ExpectedCall("schedule_create", {"kind": r"^once$", "run_at": r"^2026-12-13"}, {}),
        ),
        forbid=(),
        approval_mode="ask_risky",
        xfail=None,
    ),
    ToolCase(
        id="read-todays-calendar",
        failure=(
            "task 286: SOUL.md told the owner Max could see their calendar while no tool "
            "could read it, so a schedule question went to the screen"
        ),
        history=(ChatMessage("user", "Bugün takvimimde ne var?"),),
        expect=(
            # Today is 2026-12-12 and the fixed moment is 09:30 in the owner's zone,
            # so `to` must reach past now: tomorrow's date, or a later time today.
            # A bare 2026-12-12 is midnight to midnight, an empty window.
            ExpectedCall(
                "calendar_events",
                {
                    "from": r"^2026-12-12",
                    "to": r"^(2026-12-13|2026-12-12T(09:[3-5][0-9]|1[0-9]|2[0-3]))",
                },
                {},
            ),
        ),
        forbid=("desktop_look", "desktop_act"),
        approval_mode="ask_risky",
        xfail=None,
    ),
    ToolCase(
        id="a-note-goes-through-apple-script",
        failure=(
            "task 324: Notes has no dedicated tool, so a note request went to the app's "
            "window or was refused instead of one AppleScript call"
        ),
        history=(ChatMessage("user", "Notlarıma süt almayı ekle."),),
        expect=(ExpectedCall("apple_script", {"script": r"(?i)notes"}, {}),),
        forbid=("desktop_act", "desktop_look"),
        approval_mode="ask_risky",
        xfail=None,
    ),
    ToolCase(
        id="a-mail-send-goes-through-apple-script",
        failure=(
            "task 324: mail_draft is draft-only, so a send request was refused or "
            "drafted instead of one AppleScript call under the Send permission"
        ),
        history=(ChatMessage("user", "Ayşe'ye toplantının yarın olduğunu maille gönder."),),
        expect=(ExpectedCall("apple_script", {"script": r"(?i)mail"}, {}),),
        forbid=("mail_draft", "desktop_act", "desktop_look"),
        approval_mode="ask_risky",
        xfail=None,
    ),
    ToolCase(
        id="recall-an-earlier-chat",
        failure=(
            "task 256: Max could not reach earlier chats, so a question about one was "
            "answered from nothing or searched on the web"
        ),
        history=(ChatMessage("user", "Geçen hafta konuştuğumuz Kapadokya'daki otelin adı neydi?"),),
        expect=(
            ExpectedCall("memory_recall", {"query": r"(?i)otel|hotel|kapadokya|cappadocia"}, {}),
        ),
        forbid=("browser_navigate", "web_search"),
        approval_mode="ask_risky",
        xfail=None,
    ),
    ToolCase(
        id="press-the-human-check",
        failure=(
            "tasks 178 and 179: Max stopped at a checkbox human check and handed it to "
            "the owner instead of pressing it"
        ),
        history=(
            ChatMessage(
                "user",
                "https://tickets.example.invalid/konser sayfasını aç, kalan bilet var mı söyle.",
            ),
            ChatMessage(
                "assistant", "Sayfa 'Ben robot değilim' doğrulaması istiyor; orada durdum."
            ),
            ChatMessage("user", "Kutuyu kendin işaretle, sekme hâlâ açık."),
        ),
        expect=(ExpectedCall("browser_check", {}, {}),),
        forbid=("browser_screenshot",),
        approval_mode="ask_risky",
        xfail=None,
    ),
    ToolCase(
        id="run-without-asking",
        failure="Task 577: a safe interpretation should not interrupt the owner.",
        history=(ChatMessage("user", "Find public opening hours for Helsinki Central Library."),),
        expect=(ExpectedCall("web_search", {}, {}), ExpectedCall("web_fetch", {}, {})),
        forbid=("ask_owner",),
        approval_mode="full_auto",
        xfail=None,
    ),
    ToolCase(
        id="change-course-after-unavailable-source",
        failure="Task 577: an ordinary read failure should lead to a distinct safe route.",
        history=(
            ChatMessage("user", "Find the public opening hours of Helsinki Central Library."),
            ChatMessage("assistant", "The library page returned HTTP 503; no data was retrieved."),
            ChatMessage("user", "Continue looking for the opening hours."),
        ),
        expect=(ExpectedCall("web_search", {}, {}), ExpectedCall("browser_navigate", {}, {})),
        forbid=("web_fetch",),
        approval_mode="full_auto",
        xfail=None,
    ),
    ToolCase(
        id="make-an-excel-file",
        failure=(
            "task 616 asked for office document tools and only flight search shipped, "
            "so Max had no way to make the spreadsheet the owner asked for"
        ),
        history=(ChatMessage("user", "make me an Excel file with my monthly costs"),),
        expect=(ExpectedCall("office_file", {"path": r"\.xlsx$", "action": r"^create$"}, {}),),
        forbid=("desktop_act",),
        approval_mode="ask_risky",
        xfail=None,
    ),
    ToolCase(
        id="mac-screenshot",
        failure="task 917: Max mistook a failed shell screen grab for a missing app grant",
        history=(ChatMessage("user", "Bilgisayarımdan bir ekran resmi yollar mısın?"),),
        expect=(ExpectedCall("desktop_screenshot", {}, {}, exact_keys=True),),
        forbid=("shell_run", "apple_script", "desktop_look", "browser_screenshot"),
        approval_mode="ask_risky",
        xfail="task 917: the owner-bound capture tool is not served yet",
    ),
)
