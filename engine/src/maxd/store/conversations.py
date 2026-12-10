"""Conversations and their messages."""

import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.store.db import connect, initialize_database


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id() -> str:
    return uuid.uuid4().hex


@dataclass(frozen=True, slots=True)
class Conversation:
    """A conversation row."""

    id: str
    title: str | None
    created_at: str


@dataclass(frozen=True, slots=True)
class Message:
    """One message row in a conversation."""

    id: str
    conversation_id: str
    role: str
    text: str
    created_at: str


def _row_to_conversation(row: tuple[str, str | None, str]) -> Conversation:
    conversation_id, title, created_at = row
    return Conversation(id=conversation_id, title=title, created_at=created_at)


def _row_to_message(row: tuple[str, str, str, str, str]) -> Message:
    message_id, conversation_id, role, text, created_at = row
    return Message(
        id=message_id,
        conversation_id=conversation_id,
        role=role,
        text=text,
        created_at=created_at,
    )


@dataclass(frozen=True, slots=True)
class ConversationStore:
    """The conversations and messages tables in the engine SQLite store."""

    database_path: Path

    def initialize(self) -> None:
        """Create the store and apply migrations if needed."""
        initialize_database(self.database_path)

    def create_conversation(self, title: str | None) -> Conversation:
        """Create a conversation and return it."""
        self.initialize()
        conversation = Conversation(id=_new_id(), title=title, created_at=_utc_now())
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "INSERT INTO conversations (id, title, created_at) VALUES (?, ?, ?)",
                (conversation.id, conversation.title, conversation.created_at),
            )
        return conversation

    def list_conversations(self) -> list[Conversation]:
        """List conversations, newest first."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[str, str | None, str]]",
                connection.execute(
                    "SELECT id, title, created_at FROM conversations"
                    " ORDER BY created_at DESC, id DESC"
                ).fetchall(),
            )
        return [_row_to_conversation(row) for row in rows]

    def get_conversation(self, conversation_id: str) -> Conversation | None:
        """Return one conversation, or ``None`` when it does not exist."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "tuple[str, str | None, str] | None",
                connection.execute(
                    "SELECT id, title, created_at FROM conversations WHERE id = ?",
                    (conversation_id,),
                ).fetchone(),
            )
        return None if row is None else _row_to_conversation(row)

    def add_message(self, conversation_id: str, role: str, text: str) -> Message:
        """Append a message to a conversation and return it."""
        self.initialize()
        message = Message(
            id=_new_id(),
            conversation_id=conversation_id,
            role=role,
            text=text,
            created_at=_utc_now(),
        )
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    message.id,
                    message.conversation_id,
                    message.role,
                    message.text,
                    message.created_at,
                ),
            )
        return message

    def list_messages(self, conversation_id: str) -> list[Message]:
        """List a conversation's messages in creation order."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[str, str, str, str, str]]",
                connection.execute(
                    "SELECT id, conversation_id, role, text, created_at"
                    " FROM messages WHERE conversation_id = ?"
                    " ORDER BY created_at ASC, id ASC",
                    (conversation_id,),
                ).fetchall(),
            )
        return [_row_to_message(row) for row in rows]
