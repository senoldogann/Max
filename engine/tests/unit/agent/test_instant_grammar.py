"""Instant grammar: English/Turkish matches and near-miss corpora (task 689).

Adapted from Freefall (github.com/walidboulanouar/freefall, commit 98e1c32),
MIT License; see maxd/LICENSE-freefall.txt. Phrase lists adapted from
Freefall's tests/test_instant.py carry this same header.
"""

from collections.abc import Sequence
from importlib import resources

import pytest

from maxd.agent.instant.grammar import InstantIntent, Kind, match

Case = tuple[str, Kind, str | None, tuple[str, ...] | None]
CASES: list[Case] = [
    ("open Safari", "open", "Safari", None),
    ("please open the Safari app", "open", "Safari", None),
    ("open Visual Studio Code", "open", "Visual Studio Code", None),
    ("can you open Safari?", "open", "Safari", None),  # polite question = request
    ("focus Safari", "focus", "Safari", None),
    ("focus on Safari", "focus", "Safari", None),
    ("switch to Safari", "focus", "Safari", None),
    ("next tab", "next_tab", None, ("control", "tab")),
    ("go to the previous tab", "previous_tab", None, ("control", "shift", "tab")),
    ("new tab", "new_tab", None, ("cmd", "t")),
    ("open a new tab", "new_tab", None, ("cmd", "t")),
    ("zoom in", "zoom_in", None, ("cmd", "=")),
    ("zoom out", "zoom_out", None, ("cmd", "-")),
    ("press cmd+t", "new_tab", None, ("cmd", "t")),
    ("press ctrl+tab", "next_tab", None, ("control", "tab")),
    ("press control+shift+tab", "previous_tab", None, ("control", "shift", "tab")),
    ("press cmd+=", "zoom_in", None, ("cmd", "=")),
    ("press cmd+-", "zoom_out", None, ("cmd", "-")),
    ("Safari'yi aç", "open", "Safari", None),
    ("Safari’yi aç", "open", "Safari", None),
    ("Notlar'ı aç", "open", "Notlar", None),
    ("lütfen Safari'yi aç", "open", "Safari", None),
    ("Safari'yi açar mısın?", "open", "Safari", None),  # polite question = request
    ("Safari'yi açabilir misin?", "open", "Safari", None),
    ("Safari'ye odaklan", "focus", "Safari", None),
    ("Safari'ye geç", "focus", "Safari", None),
    ("Safari'ye odaklanır mısın?", "focus", "Safari", None),
    ("sonraki sekme", "next_tab", None, ("control", "tab")),
    ("önceki sekmeye geç", "previous_tab", None, ("control", "shift", "tab")),
    ("yeni sekme", "new_tab", None, ("cmd", "t")),
    ("yeni sekme aç", "new_tab", None, ("cmd", "t")),
    ("yakınlaştır", "zoom_in", None, ("cmd", "=")),
    ("biraz uzaklaştır", "zoom_out", None, ("cmd", "-")),
    ("cmd+t'ye bas", "new_tab", None, ("cmd", "t")),
    ("ctrl+tab'a bas", "next_tab", None, ("control", "tab")),
]
# Element commands (task 697): (phrase, kind, element name, typed value).
ELEMENT_CASES: list[tuple[str, Kind, str | None, str | None]] = [
    ("click Send", "click", "Send", None),
    ("click the second Save button", "click", "second Save button", None),
    ("click Sign in", "click", "Sign in", None),
    ("Gönder'e tıkla", "click", "Gönder", None),
    ("ikinci Kaydet düğmesine tıkla", "click", "ikinci Kaydet düğmesine", None),
    ("type 'hello Anna' into Search", "fill", "Search", "hello Anna"),
    ('write "merhaba" in the Name field', "fill", "Name field", "merhaba"),
    ("Arama alanına 'merhaba' yaz", "fill", "Arama alanına", "merhaba"),
    ("scroll down", "scroll_down", None, None),
    ("scroll up a little", "scroll_up", None, None),
    ("aşağı kaydır", "scroll_down", None, None),
    ("yukarı kaydır biraz", "scroll_up", None, None),
]

# Every chord outside the five-chord allowlist, and every single key, is None
# in both languages: Return/Enter, Delete/Backspace, Cmd+Q, Cmd+W, Ctrl+J/M/O,
# Cmd+Shift+D and Cmd+Delete included.
FORBIDDEN_KEYS = ["return", "enter", "delete", "backspace", "cmd+q", "cmd+w", "ctrl+j",
                  "ctrl+m", "ctrl+o", "cmd+shift+d", "cmd+delete", "cmd+shift+p",
                  "cmd+c", "alt+tab", "t", "tab"]  # fmt: skip
FORBIDDEN_CHORDS = ([f"press {k}" for k in FORBIDDEN_KEYS]
                    + [f"{k} tuşuna bas" for k in FORBIDDEN_KEYS]
                    + ["enter'a bas", "cmd+q'ya bas", "ctrl+j'ye bas", "t'ye bas"])  # fmt: skip

# Near misses, bucketed by why they are not commands. Every phrase is None.
NEAR_MISS_EN: dict[str, Sequence[str]] = {
    "negative": """\
don't open Safari
don't click Send
do not open Safari
never open Safari
don't press cmd+t
never zoom in
do not focus Safari
""".splitlines(),
    "past": """\
opened Safari
you opened Safari
Safari was opened
I pressed cmd+t
we zoomed in
he focused Safari
""".splitlines(),
    "question": """\
did you open Safari?
have you opened Safari?
is Safari open?
open Safari?
what did you open?
should I open Safari?
""".splitlines(),
    "conditional": """\
if you open Safari
open Safari if you can
when you open Safari, tell me
zoom in if it is small
focus Safari when it loads
press cmd+t if needed
""".splitlines(),
    "reported": """\
he said open Safari
she told me to open Safari
Anna said "open Safari"
he asked me to press cmd+t
they said zoom in
"open Safari," he said
""".splitlines(),
    "general": """\
open the settings and turn on dark mode
open the file in Safari
open it
open Safari and Mail
scroll down to the bottom
scroll the page up
again
a little more
click Send, then close it
type hello Anna into Search
type a reply to Anna
zoom in on the photo
next tab and close this one
""".splitlines(),
}
NEAR_MISS_TR: dict[str, Sequence[str]] = {
    "negative": """\
Safari'yi açma
Gönder'e tıklama
cmd+t'ye basma
Safari'ye odaklanma
yakınlaştırma
yeni sekme açma
sonraki sekmeye geçme
Safari'yi açmaz mısın?
""".splitlines(),
    "past": """\
Safari'yi açtın
Safari'yi açtım
cmd+t'ye bastın
yakınlaştırdın
Safari'ye odaklandın
sonraki sekmeye geçtin
""".splitlines(),
    "question": """\
Safari'yi açtın mı?
Safari açık mı?
Safari'yi kim açtı?
Safari'yi aç?
Safari'yi açayım mı?
sonraki sekme mi?
""".splitlines(),
    "conditional": """\
Safari'yi açarsan
cmd+t'ye basarsan
yakınlaştırırsan
Safari'ye odaklanırsan
Safari'yi açınca bana söyle
yeni sekme açarsan bana söyle
""".splitlines(),
    "reported": """\
dedi ki Safari'yi aç
Anna dedi ki Safari'yi aç
o, Safari'yi aç dedi
cmd+t'ye bas dedi
yakınlaştır dedi
Safari'ye odaklan dedi
""".splitlines(),
    "general": """\
Safari'yi aç ve maili kontrol et
ayarları açıp koyu modu aç
dosyayı Safari'de aç
onu aç
aşağı kaydır 2
yukarı kaydır 2
tekrar
biraz daha
"merhaba Anna" yaz
Gönder düğmesine tıklama
Anna'ya cevap yaz
yakınlaştır fotoğrafı
sonraki sekme ve kapat
""".splitlines(),
}
BUCKETS = {"negative", "past", "question", "conditional", "reported", "general"}


@pytest.mark.parametrize("case", CASES)
def test_matches(case: Case) -> None:
    phrase, kind, text, keys = case
    assert match(phrase) == InstantIntent(kind, text, keys, None)


@pytest.mark.parametrize("case", ELEMENT_CASES)
def test_element_matches(case: tuple[str, Kind, str | None, str | None]) -> None:
    phrase, kind, text, value = case
    assert match(phrase) == InstantIntent(kind, text, None, value)


@pytest.mark.parametrize("phrase", FORBIDDEN_CHORDS)
def test_chords_outside_the_allowlist_are_none(phrase: str) -> None:
    assert match(phrase) is None


ALL_NEAR_MISS = [p for corpus in (NEAR_MISS_EN, NEAR_MISS_TR)
                 for bucket in corpus.values() for p in bucket]  # fmt: skip


@pytest.mark.parametrize("phrase", ALL_NEAR_MISS)
def test_near_misses_go_to_the_model(phrase: str) -> None:
    assert match(phrase) is None


def test_near_miss_corpora_are_bucketed_and_at_least_forty_each() -> None:
    assert set(NEAR_MISS_EN) == BUCKETS == set(NEAR_MISS_TR)
    assert sum(len(b) for b in NEAR_MISS_EN.values()) >= 40
    assert sum(len(b) for b in NEAR_MISS_TR.values()) >= 40


def test_freefall_license_ships_with_the_package() -> None:
    # Hatch ships src/maxd as the wheel package, so a package resource here is
    # maxd/LICENSE-freefall.txt inside the built wheel.
    license_file = resources.files("maxd").joinpath("LICENSE-freefall.txt")
    assert license_file.is_file()
    assert "MIT License" in license_file.read_text(encoding="utf-8")
