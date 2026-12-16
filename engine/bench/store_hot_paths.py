"""Benchmark: the store hot paths behind the chat list, search and streaming.

Builds a synthetic store (300 chats, 10k messages, 50k run events, one
500-message chat) in a scratch directory and times the reads the owner
feels: the conversation list, a search, opening the long chat, and one
streamed delta landing in ``run_events``. A second part A/Bs the journal
settings for that per-delta commit, on a fresh connection per event (the
append path) and on one long-lived connection.

Run from engine/: ``uv run python bench/store_hot_paths.py``
"""

import asyncio
import sqlite3
import statistics
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from maxd.providers.base import TextDelta
from maxd.store import ConversationStore, RunStore, initialize_database
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect
from maxd.store.run_wake import RunChangeWaiter

CHATS = 300
MESSAGES = 10_000
EVENTS = 50_000
LONG_CHAT_MESSAGES = 500
REPEATS = 9
APPENDS = 200

_TEXT = (
    "The owner asked about the weekly plan and the agent answered with a "
    "long summary of the calendar, the budget and the trip to Istanbul. "
)


def _iso(index: int) -> str:
    day = index // 86_400
    rest = index % 86_400
    return (
        f"2026-11-{day % 28 + 1:02d}T{rest // 3600:02d}:{rest // 60 % 60:02d}:{rest % 60:02d}+00:00"
    )


def _columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def _seed(path: Path) -> tuple[str, str]:
    """Fill the store; return (long chat id, a run id with events)."""
    initialize_database(path)
    message_columns = _columns(connect(path), "messages")
    folded = "search_text" in message_columns
    long_chat = "chat-0000"
    with connect(path) as db:
        chats = [f"chat-{index:04d}" for index in range(CHATS)]
        title_columns = _columns(db, "conversations")
        for index, chat in enumerate(chats):
            title = f"Chat {index}" if index % 3 else None
            if "title_search" in title_columns and title is not None:
                keys = search_keys(title)
                db.execute(
                    "INSERT INTO conversations (id, title, created_at, title_search,"
                    " title_search_tr) VALUES (?, ?, ?, ?, ?)",
                    (chat, title, _iso(index), keys[0], keys[1]),
                )
            else:
                db.execute(
                    "INSERT INTO conversations (id, title, created_at) VALUES (?, ?, ?)",
                    (chat, title, _iso(index)),
                )
        rows = []
        for index in range(MESSAGES):
            chat = long_chat if index < LONG_CHAT_MESSAGES else chats[1 + index % (CHATS - 1)]
            text = _TEXT * 3
            if index % 997 == 0:
                text += "zebra needle"
            if index % 1499 == 0:
                text += " İSTANBUL"
            role = "user" if index % 2 == 0 else "assistant"
            if folded:
                keys = search_keys(text)
                rows.append(
                    (f"msg-{index:06d}", chat, role, text, _iso(10_000 + index), keys[0], keys[1])
                )
            else:
                rows.append((f"msg-{index:06d}", chat, role, text, _iso(10_000 + index)))
        if folded:
            db.executemany(
                "INSERT INTO messages (id, conversation_id, role, text, created_at,"
                " search_text, search_text_tr) VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        else:
            db.executemany(
                "INSERT INTO messages (id, conversation_id, role, text, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                rows,
            )
        runs = []
        for index in range(500):
            active = index == 7
            runs.append(
                (
                    f"run-{index:04d}",
                    chats[index % CHATS],
                    "running" if active else "error" if index % 7 == 0 else "done",
                    _iso(20_000 + index),
                    None if active else _iso(20_100 + index),
                )
            )
        db.executemany(
            "INSERT INTO runs (id, conversation_id, status, created_at, finished_at)"
            " VALUES (?, ?, ?, ?, ?)",
            runs,
        )
        events = [
            (
                f"run-{index % 500:04d}",
                "error" if index % 5000 == 4999 else "text_delta",
                '{"type": "text_delta", "text": "x"}',
                _iso(30_000 + index),
            )
            for index in range(EVENTS)
        ]
        db.executemany(
            "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, ?, ?, ?)",
            events,
        )
    return long_chat, "run-0007"


def _time(label: str, work: Callable[[], object], repeats: int = REPEATS) -> None:
    samples = []
    for _ in range(repeats):
        started = time.perf_counter()
        work()
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    p50 = statistics.median(samples)
    p95 = samples[min(len(samples) - 1, int(len(samples) * 0.95))]
    print(f"{label:<44} p50 {p50:8.2f} ms   p95 {p95:8.2f} ms   min {samples[0]:8.2f} ms")


def _plans(path: Path, long_chat: str, run_id: str) -> None:
    queries = {
        "list_messages": (
            "SELECT id FROM messages WHERE conversation_id = ? ORDER BY created_at, id",
            (long_chat,),
        ),
        "list_runs": (
            "SELECT id FROM runs WHERE conversation_id = ? ORDER BY created_at",
            (long_chat,),
        ),
        "terminal_error": (
            "SELECT data FROM run_events WHERE run_id = ? AND type = 'error'"
            " ORDER BY id DESC LIMIT 1",
            (run_id,),
        ),
        "activity events": (
            "SELECT id FROM run_events WHERE run_id IN (?, ?, ?)"
            " AND type IN ('tool_call', 'error') ORDER BY id",
            (run_id, "run-0008", "run-0009"),
        ),
    }
    with connect(path) as db:
        for label, (sql, params) in queries.items():
            plan = "; ".join(str(row[3]) for row in db.execute(f"EXPLAIN QUERY PLAN {sql}", params))
            print(f"plan {label:<16} {plan}")


def _journal_ab(scratch: Path) -> None:
    """Per-event commit cost by journal mode, fresh connection and reused."""
    print(f"\njournal A/B: one insert + commit per event, median of {APPENDS} (ms/event)")
    for journal, synchronous in [
        ("DELETE", "FULL"),
        ("DELETE", "NORMAL"),
        ("WAL", "FULL"),
        ("WAL", "NORMAL"),
    ]:
        for fresh in (True, False):
            path = scratch / f"journal-{journal}-{synchronous}-{fresh}.db"
            setup = sqlite3.connect(path)
            setup.execute(f"PRAGMA journal_mode = {journal}")
            setup.execute("CREATE TABLE run_events (id INTEGER PRIMARY KEY, data TEXT)")
            setup.commit()
            setup.close()
            samples = []
            reused = sqlite3.connect(path)
            reused.execute(f"PRAGMA synchronous = {synchronous}")
            for index in range(APPENDS):
                started = time.perf_counter()
                if fresh:
                    db = sqlite3.connect(path)
                    db.execute(f"PRAGMA synchronous = {synchronous}")
                    db.execute("INSERT INTO run_events (data) VALUES (?)", ("x" * 200,))
                    db.commit()
                    db.close()
                else:
                    reused.execute("INSERT INTO run_events (data) VALUES (?)", ("x" * 200,))
                    reused.commit()
                samples.append((time.perf_counter() - started) * 1000)
                _ = index
            reused.close()
            samples.sort()
            kind = "fresh connection" if fresh else "one connection  "
            print(
                f"  journal={journal:<6} synchronous={synchronous:<6} {kind}"
                f"  p50 {statistics.median(samples):7.3f}"
                f"  p90 {samples[int(len(samples) * 0.9)]:7.3f}"
            )


def _percentile(samples: list[float], fraction: float) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))]


async def _streaming(path: Path, long_chat: str, run_id: str) -> None:
    """200 deltas to two SSE-style readers while the loop is watched.

    The writer and readers take the same paths as production: appends
    and stream_batch on worker threads, readers woken in-process, the
    message list read in a thread like its sync route. A 10 ms ticker
    measures how late the loop itself runs.
    """
    conversations = ConversationStore(path)
    runs = RunStore(path)

    async def read_messages() -> float:
        started = time.perf_counter()
        await asyncio.to_thread(conversations.list_messages, long_chat)
        return (time.perf_counter() - started) * 1000

    for _ in range(3):
        await read_messages()
    idle = [await read_messages() for _ in range(20)]
    lags: list[float] = []
    stop = asyncio.Event()

    async def ticker() -> None:
        expected = time.perf_counter()
        while not stop.is_set():
            expected += 0.01
            await asyncio.sleep(max(0.0, expected - time.perf_counter()))
            lags.append(max(0.0, (time.perf_counter() - expected) * 1000))

    _status, _started, existing = runs.stream_batch(run_id, 0)
    start_id = existing[-1].id if existing else 0

    async def reader() -> int:
        sent = start_id
        seen = 0
        while seen < 200:
            with RunChangeWaiter(path, run_id) as waiter:
                _status, _started, events = await asyncio.to_thread(runs.stream_batch, run_id, sent)
                for event in events:
                    sent = event.id
                    seen += 1
                if seen < 200:
                    await waiter.wait(1.0)
        return seen

    async def writer() -> None:
        for index in range(200):
            await asyncio.to_thread(runs.append_event, run_id, TextDelta(f"delta {index}"))
            await asyncio.sleep(0.005)

    ticking = asyncio.create_task(ticker())
    readers = [asyncio.create_task(reader()) for _ in range(2)]
    writing = asyncio.create_task(writer())
    during: list[float] = []
    while not writing.done():
        during.append(await read_messages())
        await asyncio.sleep(0.01)
    await writing
    seen = await asyncio.gather(*readers)
    stop.set()
    await ticking
    print(
        f"streaming 200 deltas to 2 readers: seen={seen} "
        f"loop lag p50 {_percentile(lags, 0.5):.2f} ms p99 {_percentile(lags, 0.99):.2f} ms"
    )
    print(
        f"list_messages idle p50 {_percentile(idle, 0.5):.2f} ms "
        f"p95 {_percentile(idle, 0.95):.2f} ms; while streaming "
        f"p50 {_percentile(during, 0.5):.2f} ms p95 {_percentile(during, 0.95):.2f} ms"
    )


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="maxd-bench-") as scratch_name:
        scratch = Path(scratch_name)
        path = scratch / "maxd.db"
        long_chat, run_id = _seed(path)
        conversations = ConversationStore(path)
        runs = RunStore(path)
        print(f"synthetic store: {CHATS} chats, {MESSAGES} messages, {EVENTS} run events")
        _time("list_conversations (no query)", lambda: conversations.list_conversations(None))
        _time("search 'zebra needle'", lambda: conversations.list_conversations("zebra needle"))
        _time("search 'istanbul'", lambda: conversations.list_conversations("istanbul"))
        _time(
            f"list_messages ({LONG_CHAT_MESSAGES}-message chat)",
            lambda: conversations.list_messages(long_chat),
        )
        _time("list_runs (long chat)", lambda: runs.list_runs(long_chat))
        _time("terminal_error", lambda: runs.terminal_error(run_id))
        _time("stream_batch (caught up)", lambda: runs.stream_batch(run_id, 10**9))
        counter = [0]

        def append() -> None:
            counter[0] += 1
            runs.append_event(run_id, TextDelta(f"delta {counter[0]}"))

        _time("append_event (one delta)", append, repeats=APPENDS)
        _plans(path, long_chat, run_id)
        asyncio.run(_streaming(path, long_chat, run_id))
        _journal_ab(scratch)


if __name__ == "__main__":
    main()
