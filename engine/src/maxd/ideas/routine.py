"""The built-in daily routine starter: a morning summary schedule the owner can accept.

The model proposes every other idea; this one ships with Max, so a new
owner has one useful routine to accept before any goal or memory exists.
It is an ordinary schedule idea: accepting it saves a disabled
``ask_risky`` schedule like any other. Dismissing or accepting it, in
either language, keeps it away for good, even after the owner deletes the
schedule. It is not offered while the owner already has a similar schedule.
"""

from maxd.ideas.models import ScheduleIdea
from maxd.schedules.models import ScheduleOut

#: 08:30 every day, in the zone the idea is stored with: the owner's own.
MORNING_SUMMARY_CRON = "30 8 * * *"

_ENGLISH = ScheduleIdea(
    kind="schedule",
    title="Morning summary",
    why="Start each day with a short summary at 08:30.",
    prompt=(
        "Prepare my short morning summary: today's weather where I am, the main news "
        "headlines, and the next step for each of my active goals."
    ),
    cron=MORNING_SUMMARY_CRON,
)
_TURKISH = ScheduleIdea(
    kind="schedule",
    title="Sabah özeti",
    why="Güne her sabah 08:30’da kısa bir özetle başla.",
    prompt=(
        "Kısa sabah özetimi hazırla: bulunduğum yerde bugünün hava durumu, öne çıkan haber "
        "başlıkları ve aktif hedeflerimin her biri için sıradaki adım."
    ),
    cron=MORNING_SUMMARY_CRON,
)

#: The starter in every language it ships in: one idea, however it is worded.
#: An idea is known by its kind, prompt and cron (``idea_key``), never by its
#: title or why, so rewording a why (the Turkish one gained its curly
#: apostrophe) keeps an open or dismissed starter recognised; a new prompt
#: would need the old one kept here as another variant.
MORNING_SUMMARY_VARIANTS: tuple[ScheduleIdea, ...] = (_ENGLISH, _TURKISH)

#: Words that make a morning schedule a summary, compared casefolded.
_SUMMARY_WORDS = ("summary", "summarize", "brief", "digest", "özet", "bülten")
#: Local hours a summary schedule counts as a morning one.
_MORNING_HOURS = range(5, 12)


def morning_summary_idea(locale: str) -> ScheduleIdea:
    """The starter in the owner's language: Turkish for a Turkish locale, else English."""
    return _TURKISH if locale.casefold().startswith("tr") else _ENGLISH


def _fires_every_morning(cron: str) -> bool:
    """A cron that fires on every day of every month at some morning hour."""
    fields = cron.split()
    if len(fields) != 5:
        return False
    _, hours, day_of_month, month, _ = fields
    if day_of_month != "*" or month != "*":
        return False
    return any(hour.isdigit() and int(hour) in _MORNING_HOURS for hour in hours.split(","))


def _is_morning_summary(schedule: ScheduleOut) -> bool:
    if schedule.kind != "cron" or schedule.cron is None:
        return False
    prompt = " ".join(schedule.prompt.split()).casefold()
    if prompt in {" ".join(idea.prompt.split()).casefold() for idea in MORNING_SUMMARY_VARIANTS}:
        return True
    return _fires_every_morning(schedule.cron) and any(word in prompt for word in _SUMMARY_WORDS)


def has_morning_summary(schedules: list[ScheduleOut]) -> bool:
    """Whether any schedule, on or off, already is a morning summary.

    Either the starter itself, accepted earlier in either language, or the
    owner's own daily cron at a morning hour whose prompt asks for a
    summary, brief or digest.
    """
    return any(_is_morning_summary(schedule) for schedule in schedules)
