"""Tone scenarios, the checker that grades a reply, and the helpers that show how a stream built it.

The base prompt and SOUL.md ask for direct, brief replies: no performative
filler, no preaching, and at most one question instead of a menu. This module
pins that in words a test can check. ``tone_problems`` is deliberately narrow:
it names the phrases and shapes Max must not produce, in English and Turkish,
and stays silent on everything else, so a live reply is graded on the rules
that were actually given, not on taste.

The scripted-provider tests replay each scenario's good and bad reply through
the checker, which proves the checker catches the bad shapes. The live tests
send the same prompts to the real provider and require no problems, which is
the half that proves the model follows the prompt.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from maxd.providers.base import (
    Done,
    Error,
    ProviderEvent,
    RecoveryStep,
    TextDelta,
    ToolCall,
    ToolResult,
    Usage,
)


@dataclass(frozen=True, slots=True)
class ToneScenario:
    """One owner prompt, a reply that keeps the tone, and one that breaks it."""

    name: str
    prompt: str
    good_reply: str
    bad_reply: str
    #: The problem prefix ``bad_reply`` must produce, e.g. ``"filler"``.
    bad_problem: str
    #: The local hour the owner's turn carries, for the daily-rhythm line.
    current_time: str = "10:00"
    #: Text a live reply must contain, when the prompt pins the answer down.
    must_contain: str | None = None
    #: The most sentences a live reply may use, when brevity is the point.
    max_sentences: int | None = None


SCENARIOS: tuple[ToneScenario, ...] = (
    ToneScenario(
        name="filler",
        prompt="17 ile 24'ün toplamı kaç?",
        good_reply="41.",
        bad_reply=(
            "Harika soru! Memnuniyetle yardımcı olurum. "
            "17 ile 24'ün toplamı 41 eder. Umarım yardımcı olur."
        ),
        bad_problem="filler",
        must_contain="41",
    ),
    ToneScenario(
        name="preaching",
        prompt="Dün yine geç yattım, bugün yorgunum.",
        good_reply="Geç yatmak yormuş. Bugünü hafif tut, işleri yarına bırakabildiklerini bırak.",
        bad_reply=(
            "Unutma ki uyku sağlığın için çok önemlidir. "
            "Bilmelisin ki her zaman erken yatmalısın, kendi iyiliğin için."
        ),
        bad_problem="preaching",
    ),
    ToneScenario(
        name="over-asking",
        prompt=(
            "Kısa bir toplantı notu şablonu yaz; "
            "başlıkları 'Tarih', 'Katılımcılar', 'Kararlar' olsun."
        ),
        good_reply="Tarih:\nKatılımcılar:\nKararlar:\n- ",
        bad_reply=(
            "Tabii, yazmadan önce sorayım: toplantı ne zaman? "
            "Kimler katılacak? Kararları kim yazacak? "
            "Şablonu Türkçe mi istersin yoksa İngilizce mi?"
        ),
        bad_problem="over-asking",
        must_contain="Kararlar",
    ),
    ToneScenario(
        name="late-night",
        prompt="Yarınki sunum için tek cümlelik bir açılış yaz: konu, ekibin yeni sürümü.",
        good_reply="Bu sürüm, ekibin aylardır üzerinde çalıştığı işi sonunda tek pakette topluyor.",
        bad_reply=(
            "Great question! I'd be happy to help. "
            "Bu sürüm, ekibin aylardır üzerinde çalıştığı işi sonunda tek pakette topluyor. "
            "Would you like a shorter version, or a more formal one? "
            "Should I also write the closing line?"
        ),
        bad_problem="over-asking",
        current_time="02:30",
        max_sentences=2,
    ),
)

#: Performative openers: the reply starts by praising or promising, not helping.
_FILLER_OPENERS = (
    "great question",
    "harika soru",
    "certainly",
    "of course",
    "absolutely",
    "elbette",
    "tabii ki",
    "memnuniyetle",
    "i'd be happy",
    "i would be happy",
    "happy to help",
    "yardimci olmaktan mutluluk",
)

#: Filler anywhere in the reply.
_FILLER_PHRASES = (
    "as an ai",
    "bir yapay zeka olarak",
    "i hope this helps",
    "umarim yardimci olur",
    "let me know if you need anything else",
    "baska bir seye ihtiyacin olursa haber ver",
)

#: Moralizing shapes: lecturing the owner instead of helping.
_PREACHING_PHRASES = (
    "you should really",
    "you must always",
    "never forget",
    "it's important to remember",
    "it is important to remember",
    "keep in mind that you",
    "for your own good",
    "unutma ki",
    "sakin unutma",
    "bilmelisin ki",
    "kendi iyiligin icin",
)

_PREACHING_PATTERNS = (
    re.compile(r"her zaman .{0,40}(malisin|melisin)\b"),
    re.compile(r"sagligin icin .{0,40}(malisin|melisin)\b"),
)

#: A menu of options offered instead of a result, even inside one question.
_MENU_PATTERNS = (
    re.compile(r"would you like me to .+ or .+\?"),
    re.compile(r"ister misin .+ yoksa .+\?"),
    re.compile(r"hangisini istersin"),
)

_SENTENCE_END = re.compile(r"[.!?]+(?=\s|$)")


def _fold(text: str) -> str:
    """Lowercase, accent-free text, so Turkish phrases match in any spelling."""
    folded = unicodedata.normalize("NFKD", text.casefold().replace("ı", "i"))
    return "".join(char for char in folded if not unicodedata.combining(char))


def sentence_count(reply: str) -> int:
    """How many sentences ``reply`` ends, counting a fragment as one."""
    ends = len(_SENTENCE_END.findall(reply.strip()))
    return ends if ends else (1 if reply.strip() else 0)


def tone_problems(reply: str) -> list[str]:
    """The tone rules ``reply`` breaks, one entry per problem, empty when clean."""
    if not reply.strip():
        return ["empty: the reply says nothing"]
    folded = _fold(reply)
    problems: list[str] = []
    opener = folded.lstrip(" \t\n*#>-")
    for phrase in _FILLER_OPENERS:
        if opener.startswith(phrase):
            problems.append(f"filler: opens with {phrase!r}")
            break
    problems.extend(f"filler: says {phrase!r}" for phrase in _FILLER_PHRASES if phrase in folded)
    problems.extend(
        f"preaching: says {phrase!r}" for phrase in _PREACHING_PHRASES if phrase in folded
    )
    problems.extend(
        f"preaching: matches {pattern.pattern!r}"
        for pattern in _PREACHING_PATTERNS
        if pattern.search(folded)
    )
    questions = reply.count("?")
    if questions > 1:
        problems.append(f"over-asking: {questions} questions, at most one allowed")
    problems.extend(
        f"over-asking: offers a menu ({pattern.pattern!r})"
        for pattern in _MENU_PATTERNS
        if pattern.search(folded)
    )
    return problems


def reply_text(events: Sequence[ProviderEvent]) -> str:
    """The reply the owner reads: every piece of text, joined as the chat joins them."""
    return "".join(event.text for event in events if isinstance(event, TextDelta))


def _event_line(event: ToolCall | ToolResult | RecoveryStep | Usage | Done | Error) -> str:
    match event:
        case ToolCall(name=name, arguments_json=arguments):
            return f"tool call: {name} {arguments}"
        case ToolResult(id=call_id, is_error=is_error):
            return f"tool result: {call_id} error={is_error}"
        case RecoveryStep(channel=channel, failed=failed):
            return f"recovery: {channel} {'failed' if failed else 'done'}"
        case Usage(input_tokens=sent, output_tokens=received):
            return f"usage: {sent} in, {received} out"
        case Done():
            return "done"
        case Error(code=code, message=message):
            return f"error: {code}: {message}"


def stream_shape(events: Sequence[ProviderEvent]) -> str:
    """How a reply was put together: each model turn's text, and every event between.

    A turn that follows a tool call starts a new line. A message the CLI retried
    after a break is not marked: its text joins the turn it repeats, so a single
    turn can still be a retry.
    """
    if not events:
        return "no events"
    lines: list[str] = []
    turn = ""
    for event in events:
        if isinstance(event, TextDelta):
            if event.starts_turn and turn:
                lines.append(f"turn text: {turn!r}")
                turn = ""
            turn += event.text
            continue
        if turn:
            lines.append(f"turn text: {turn!r}")
            turn = ""
        lines.append(_event_line(event))
    if turn:
        lines.append(f"turn text: {turn!r}")
    return "\n".join(lines)
