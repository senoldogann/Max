"""Recall past conversations over the folded message search (task 256).

No summaries and no new index: the query is split into terms, each
folded the way migration 15's columns were (``search_keys``, Turkish
I included), and matched with ``instr()`` over the stored folded
text. Every term must match somewhere in a conversation (title or
messages); when nothing matches all terms, any term may match.
Conversations rank by how many terms they cover, then by newest
activity (task 775), and a conversation's snippets cover distinct
terms before repeating one, so a later correction carrying the rare
term is not crowded out by earlier tentative matches.

Only the owner's chats are eligible: a conversation must be of kind
``chat`` with a chat run (``prompt_version`` recorded, no schedule),
so a dedicated schedule chat, an engine conversation (memory tidy,
ideas) and the current conversation stay out. A reminder that fires
inside an owner chat hides only its own generated event and the turns
linked to that run, never the chat or the owner's genuine turns
(task 774). A deleted chat has no rows, so it cannot come back.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from unicodedata import combining, normalize

from maxd.store.conversation_text import display_title, search_keys
from maxd.store.db import connect

MAX_CONVERSATIONS = 5
MAX_SNIPPETS = 3
SNIPPET_CHARS = 200
MAX_TERMS = 8


@dataclass(frozen=True, slots=True)
class RecallHit:
    conversation_id: str
    title: str
    last_activity: str
    snippets: tuple[str, ...]
    #: Whether untrusted text entered that conversation (task 319): an
    #: excerpt of it taints the conversation the excerpt enters.
    tainted: bool


@dataclass(frozen=True, slots=True)
class _Candidate:
    """One matching message that could become a snippet."""

    terms: frozenset[int]
    #: Row order; within a conversation it is chronological.
    order: int
    text: str


@dataclass
class _Conversation:
    tainted: bool
    title: str | None
    first_user_text: str | None
    last_activity: str
    matched_terms: set[int]
    candidates: list[_Candidate]


def _ascii_fold(text: str) -> str:
    """Diacritic-free fold, so an ASCII query (``isik``) finds ``ışık``."""
    folded = normalize("NFKD", text.casefold()).translate(str.maketrans({"ı": "i"}))
    return "".join(char for char in folded if not combining(char))


#: The stored folded columns with Turkish diacritics stripped in SQL,
#: matching ``_ascii_fold`` for the letters search text can carry.
def _ascii_column(column: str) -> str:
    expression = column
    for source, target in (
        ("ş", "s"),
        ("ğ", "g"),
        ("ü", "u"),
        ("ö", "o"),
        ("ç", "c"),
        ("ı", "i"),
        ("â", "a"),
        ("î", "i"),
        ("û", "u"),
    ):
        expression = f"replace({expression}, '{source}', '{target}')"
    return expression


type _Term = tuple[str, str, str]


def _terms(query: str) -> list[_Term]:
    seen: dict[_Term, None] = {}
    for word in query.split():
        folded, turkish = search_keys(word)
        seen.setdefault((folded, turkish, _ascii_fold(word)))
    return list(seen)[:MAX_TERMS]


def _snippet(text: str, terms: list[_Term]) -> str | None:
    """About ``SNIPPET_CHARS`` of ``text`` around its first term hit."""
    collapsed = " ".join(text.split())
    folded, turkish = search_keys(collapsed)
    ascii_folded = _ascii_fold(collapsed)
    hits = [
        index
        for term, term_tr, term_ascii in terms
        for index in (folded.find(term), turkish.find(term_tr), ascii_folded.find(term_ascii))
        if index >= 0
    ]
    if not hits:
        return None
    start = max(0, min(hits) - SNIPPET_CHARS // 4)
    end = min(len(collapsed), start + SNIPPET_CHARS)
    start = max(0, end - SNIPPET_CHARS)
    piece = collapsed[start:end]
    return ("…" if start else "") + piece + ("…" if end < len(collapsed) else "")


def _choose_snippets(candidates: list[_Candidate], terms: list[_Term]) -> tuple[str, ...]:
    """Up to ``MAX_SNIPPETS`` excerpts covering distinct terms first.

    Greedy by new terms covered, then by the message's own coverage,
    then by recency (a later correction supersedes a tentative match);
    slots left once every term is covered fill the same way. The
    chosen excerpts read in chronological order.
    """
    # An exact repeat keeps only its latest occurrence.
    pool = list({candidate.text: candidate for candidate in candidates}.values())
    chosen: list[tuple[int, str]] = []
    covered: set[int] = set()
    while pool and len(chosen) < MAX_SNIPPETS:
        best = max(
            pool,
            key=lambda candidate: (
                len(candidate.terms - covered),
                len(candidate.terms),
                candidate.order,
            ),
        )
        pool.remove(best)
        snippet = _snippet(best.text, terms)
        if snippet is None or any(snippet == taken for _, taken in chosen):
            continue
        chosen.append((best.order, snippet))
        covered |= best.terms
    return tuple(snippet for _, snippet in sorted(chosen))


def _rows(
    connection: sqlite3.Connection, terms: list[_Term], current_run_id: str
) -> list[tuple[str, int, str | None, str | None, str, str]]:
    """Matching messages of eligible chats, newest activity first.

    One row per matching message: conversation id, stored title,
    first owner text, last activity, message text. A title-only match
    still needs a row, so the title rides along as a pseudo-message
    the caller turns into a snippet only when no message matched.
    """
    message_match = " OR ".join(
        "(instr(m.search_text, ?) > 0 OR instr(m.search_text_tr, ?) > 0"
        f" OR instr({_ascii_column('m.search_text')}, ?) > 0)"
        for _ in terms
    )
    title_match = " OR ".join(
        "(instr(c.title_search, ?) > 0 OR instr(c.title_search_tr, ?) > 0"
        f" OR instr({_ascii_column('c.title_search')}, ?) > 0)"
        for _ in terms
    )
    parameters: list[str] = [current_run_id]
    for term in terms:
        parameters += list(term)
    for term in terms:
        parameters += list(term)
    return cast(
        "list[tuple[str, int, str | None, str | None, str, str]]",
        connection.execute(
            f"""
            SELECT c.id, c.tainted, c.title,
                   (SELECT m2.text FROM messages m2
                     WHERE m2.conversation_id = c.id AND m2.role = 'user'
                       AND m2.kind IS NULL
                     ORDER BY m2.created_at, m2.id LIMIT 1),
                   (SELECT max(m3.created_at) FROM messages m3
                     WHERE m3.conversation_id = c.id) AS last_at,
                   m.text
            FROM conversations c
            JOIN messages m ON m.conversation_id = c.id
            WHERE c.kind = 'chat'
              AND c.id IS NOT (SELECT conversation_id FROM runs WHERE id = ?)
              AND EXISTS (SELECT 1 FROM runs r WHERE r.conversation_id = c.id
                            AND r.prompt_version IS NOT NULL AND r.schedule_id IS NULL)
              AND m.kind IS NULL
              AND NOT EXISTS (SELECT 1 FROM runs r WHERE r.id = m.run_id
                                AND r.schedule_id IS NOT NULL)
              AND (({message_match}) OR ({title_match}))
            ORDER BY last_at DESC, c.id DESC, m.created_at, m.id
            """,
            parameters,
        ).fetchall(),
    )


def recall(database_path: Path, query: str, current_run_id: str) -> list[RecallHit]:
    """Up to five past chats matching ``query``.

    Chats covering every term exclude partial matches; within the
    eligible set, term coverage ranks first and newest activity
    breaks ties (the row order, which the sort keeps stable).
    """
    terms = _terms(query)
    if not terms:
        return []
    with closing(connect(database_path)) as connection:
        rows = _rows(connection, terms, current_run_id)
    conversations: dict[str, _Conversation] = {}
    for order, (conversation_id, tainted, title, first_user, last_at, text) in enumerate(rows):
        found = conversations.get(conversation_id)
        if found is None:
            found = _Conversation(tainted == 1, title, first_user, last_at, set(), [])
            conversations[conversation_id] = found
            if title:
                folded, turkish = search_keys(title)
                found.matched_terms.update(
                    index
                    for index, (term, term_tr, term_ascii) in enumerate(terms)
                    if term in folded or term_tr in turkish or term_ascii in _ascii_fold(title)
                )
        folded, turkish = search_keys(text)
        matched = {
            index
            for index, (term, term_tr, term_ascii) in enumerate(terms)
            if term in folded or term_tr in turkish or term_ascii in _ascii_fold(text)
        }
        if not matched:
            continue  # the row matched on the title only
        found.matched_terms.update(matched)
        found.candidates.append(_Candidate(frozenset(matched), order, text))
    items = list(conversations.items())
    every = [item for item in items if len(item[1].matched_terms) == len(terms)]
    ranked = sorted(every or items, key=lambda item: -len(item[1].matched_terms))
    hits: list[RecallHit] = []
    for conversation_id, found in ranked[:MAX_CONVERSATIONS]:
        snippets = _choose_snippets(found.candidates, terms) or (
            _snippet(found.title or "", terms) or (found.title or ""),
        )
        hits.append(
            RecallHit(
                conversation_id,
                display_title(found.title, found.first_user_text) or "Untitled chat",
                found.last_activity[:10],
                snippets,
                found.tainted,
            )
        )
    return hits
