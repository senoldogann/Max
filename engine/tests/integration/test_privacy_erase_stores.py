"""The erase against the stores main added after the export-and-erase task.

Found while merging main into the export-and-erase branch (task 457): the
erase listed the tables and files of its own time, so a resumed run's claim
(task 333) made it fail on a foreign key, and the skills (task 236), the keyed
memory history (task 543), crashed temp copies of MEMORY.md and the ideas, and
the freed pages of the store all kept the owner's text after it said "erased".

Every test builds ``Settings(data_dir=tmp_path)``; nothing here can touch the
owner's install.
"""

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.privacy.erase import ERASE_TABLES, KEPT_TABLES, erase_max
from maxd.settings import Settings
from maxd.store import ConversationStore
from maxd.store.db import connect, migrate
from maxd.store.mail_drafts import MailDraftStore, ReplyNotice
from maxd.store.media import MediaStore

_CHAT_MARK = "zqxchatmarkerowner"
_MEMORY_MARK = "zqxmemorymarkerowner"
_SKILL_MARK = "zqxskillmarkerowner"
#: The smallest valid PNG: one transparent pixel.
_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d4944415478da63fcffff3f0300050001ff5ba5e6a10000000049454e44ae426082"
)


def _rows(settings: Settings, table: str) -> int:
    with closing(connect(settings.database_path)) as db:
        row = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    return cast(int, row[0])


def _seed_runs(settings: Settings) -> str:
    store = ConversationStore(settings.database_path)
    chat = store.create_conversation(f"Plan {_CHAT_MARK}")
    _ = store.add_message(chat.id, "user", f"Remember {_CHAT_MARK} " * 40)
    now = datetime.now(UTC).isoformat()
    with closing(connect(settings.database_path)) as db, db:
        for run_id in ("r1", "r2"):
            db.execute(
                "INSERT INTO runs(id, conversation_id, status, created_at)"
                " VALUES (?, ?, 'done', ?)",
                (run_id, chat.id, now),
            )
        db.execute(
            "INSERT INTO run_resumes(original_run_id, new_run_id, kind, note, created_at)"
            " VALUES ('r1', 'r2', 'manual', ?, ?)",
            (f"Resume {_CHAT_MARK}", now),
        )
    return chat.id


def _seed_skills(settings: Settings, chat_id: str) -> None:
    stamp = datetime.now(UTC).timestamp()
    with closing(connect(settings.database_path)) as db, db:
        db.execute("INSERT INTO saved_skills VALUES ('k1', 'weekly-report', 1, NULL)")
        db.execute(
            "INSERT INTO skill_revisions VALUES ('k1', 1, 'Weekly report', ?)",
            (f"Write it {_SKILL_MARK}",),
        )
        db.execute("INSERT INTO skill_invocations VALUES ('r1', 'k1', 1, 'digest')")
        db.execute(
            "INSERT INTO skill_proposals(id, run_id, conversation_id, slug, title,"
            " instructions, digest, status, created_at, expires_at)"
            " VALUES ('p1', 'r2', ?, 'other', 'Other', ?, 'd', 'pending', ?, ?)",
            (chat_id, f"Do it {_SKILL_MARK}", stamp, stamp + 3600),
        )


def _seed_memory_history(settings: Settings) -> None:
    now = datetime.now(UTC).isoformat()
    with closing(connect(settings.database_path)) as db, db:
        db.execute(
            "INSERT INTO memory_changes(batch_id, state, actor, op, key_hash, after_text,"
            " file_before_sha256, file_after_sha256, created_at)"
            " VALUES ('b1', 'committed', 'agent', 'add', 'h', ?, 'a', 'b', ?)",
            (f"Owner likes {_MEMORY_MARK}", now),
        )
        db.execute(
            "INSERT INTO memory_tombstones(key_hash, kind, text_hash, state, batch_id,"
            " forgotten_at) VALUES ('h', 'forget', 't', 'committed', 'b1', ?)",
            (now,),
        )


def test_erase_survives_a_resumed_run_and_removes_its_claim(tmp_path: Path) -> None:
    """run_resumes holds its runs by FK (task 333); the erase failed on it."""
    settings = Settings(data_dir=tmp_path)
    _ = _seed_runs(settings)
    _ = erase_max(settings)
    assert _rows(settings, "run_resumes") == 0
    assert _rows(settings, "runs") == 0


def test_erase_removes_the_owner_skills_and_the_memory_history(tmp_path: Path) -> None:
    """Saved skills (task 236) and memory history (task 543) hold the owner's text."""
    settings = Settings(data_dir=tmp_path)
    chat_id = _seed_runs(settings)
    _seed_skills(settings, chat_id)
    _seed_memory_history(settings)
    _ = erase_max(settings)
    for table in (
        "skill_proposals",
        "skill_invocations",
        "skill_revisions",
        "saved_skills",
        "memory_changes",
        "memory_tombstones",
    ):
        assert _rows(settings, table) == 0, table


def test_erase_leaves_no_owner_text_in_the_store_files(tmp_path: Path) -> None:
    """A plain DELETE keeps the text in freed pages and the WAL until reused."""
    settings = Settings(data_dir=tmp_path)
    chat_id = _seed_runs(settings)
    _seed_skills(settings, chat_id)
    _seed_memory_history(settings)
    _ = erase_max(settings)
    for path in tmp_path.glob("maxd.sqlite3*"):
        raw = path.read_bytes()
        for mark in (_CHAT_MARK, _MEMORY_MARK, _SKILL_MARK):
            assert mark.encode() not in raw, (path.name, mark)


def test_erase_removes_temp_copies_a_crashed_write_left(tmp_path: Path) -> None:
    """MEMORY.md, SOUL.md and ideas.json are written through a temp file beside them."""
    settings = Settings(data_dir=tmp_path)
    _ = ConversationStore(settings.database_path).create_conversation("Plan")
    leftovers = (".MEMORY.md.a1b2.tmp", ".SOUL.md.c3d4.tmp", ".ideas-e5f6.tmp")
    for name in leftovers:
        (tmp_path / name).write_text(_MEMORY_MARK, encoding="utf-8")
    kept = tmp_path / ".settings-g7h8.tmp"
    kept.write_text("{}", encoding="utf-8")
    result = erase_max(settings)
    assert result.failed_paths == ()
    for name in leftovers:
        assert not (tmp_path / name).exists(), name
    # Settings are kept by design, so their temp copy is not the erase's to take.
    assert kept.exists()


def test_every_table_is_erased_or_kept_by_name(tmp_path: Path) -> None:
    """review-386 finding 11: nothing forced a decision when a migration added
    a table; merging main, run_resumes, the skill tables and the memory
    history were found by hand."""
    with closing(connect(tmp_path / "maxd.sqlite3")) as db:
        migrate(db)
        tables = {
            cast(str, row[0])
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        }
    erased, kept = set(ERASE_TABLES), set(KEPT_TABLES)
    assert not erased & kept
    assert tables == erased | kept, (tables - erased - kept, erased | kept - tables)


def test_erase_removes_the_memory_review_bookkeeping(tmp_path: Path) -> None:
    """Task 546 slice 1 added memory_review_state/_days: the loose
    fingerprint is a hash of owner text and the seeded cooldown must
    not outlive an owner erase."""
    settings = Settings(data_dir=tmp_path)
    _ = _seed_runs(settings)
    now = datetime.now(UTC).isoformat()
    with closing(connect(settings.database_path)) as db, db:
        db.execute(
            "UPDATE memory_review_state SET last_finished_at = ?,"
            " loose_fingerprint = 'fingerprint-of-owner-text'",
            (now,),
        )
        db.execute(
            "INSERT INTO memory_review_days(day, passes, updated_at) VALUES ('2026-12-15', 2, ?)",
            (now,),
        )
    result = erase_max(settings)
    assert _rows(settings, "memory_review_state") == 0
    assert _rows(settings, "memory_review_days") == 0
    # The rows are counted, not silently cascaded away.
    assert result.removed_rows >= 2 + 1 + 2  # bookkeeping + chat + its two runs


def test_erase_removes_the_reflection_bookkeeping(tmp_path: Path) -> None:
    """Task 544 slice 1 added memory_reflection_failures/_days; the
    failure rows name a conversation and the day rows must not survive
    an owner erase (independent review, blocker)."""
    settings = Settings(data_dir=tmp_path)
    chat_id = _seed_runs(settings)
    now = datetime.now(UTC).isoformat()
    with closing(connect(settings.database_path)) as db, db:
        db.execute(
            "INSERT INTO memory_reflection_failures"
            "(conversation_id, watermark, failures, last_failed_at) VALUES (?, ?, 1, ?)",
            (chat_id, now, now),
        )
        db.execute(
            "INSERT INTO memory_reflection_days(day, passes, updated_at)"
            " VALUES ('2026-12-15', 3, ?)",
            (now,),
        )
    result = erase_max(settings)
    assert _rows(settings, "memory_reflection_failures") == 0
    assert _rows(settings, "memory_reflection_days") == 0
    # Both rows are counted, not silently cascaded away.
    assert result.removed_rows >= 2 + 1 + 2  # bookkeeping + chat + its two runs


def test_erase_removes_fetched_card_pictures_and_their_rows(tmp_path: Path) -> None:
    """Task 574 security review: the erase listed neither the ``media``
    table nor the ``artifacts/`` folder task 626 added, so a card
    picture's file, its address hash and its row stayed after an erase."""
    settings = Settings(data_dir=tmp_path)
    _ = ConversationStore(settings.database_path).create_conversation("Plan")
    media_id = MediaStore(settings.database_path, settings.media_dir).save(
        "https://shop.example/picture.png", _PNG, "image/png", datetime.now(UTC)
    )
    assert media_id
    assert any(settings.media_dir.iterdir())
    assert _rows(settings, "media") == 1
    result = erase_max(settings)
    assert result.failed_paths == ()
    assert _rows(settings, "media") == 0
    assert not (tmp_path / "artifacts").exists()


def test_erase_survives_a_saved_mail_draft_and_removes_it(tmp_path: Path) -> None:
    """Found in review-522-r4: mail_drafts holds its chat and run by FK
    (task 612) and neither table was in the erase, so once Max had saved
    one draft every erase failed on a foreign key and erased nothing."""
    settings = Settings(data_dir=tmp_path)
    chat_id = _seed_runs(settings)
    store = MailDraftStore(settings.database_path)
    store.record(chat_id, "r1", "draft-1@mac")
    [draft] = store.pending(datetime(2000, 1, 1, tzinfo=UTC))
    notice = ReplyNotice("A reply to your draft arrived in Mail.", None, None)
    assert store.deliver(draft, "reply-1@x", notice)
    _ = erase_max(settings)
    assert _rows(settings, "mail_draft_replies") == 0
    assert _rows(settings, "mail_drafts") == 0
    assert _rows(settings, "runs") == 0
