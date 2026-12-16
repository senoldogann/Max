"""A reply's quote in the prompt, built at claim time (docs/rich-replies.md, task 641).

The quoted words are copied into the run's input when the run is claimed:
they are never stored a second time and never become a history message of
their own. Only the message the run answers carries its quote; an earlier
reply travels as the owner wrote it. A reply steered into a running run
(task 340) carries its quote too, inside its steering fence.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from secrets import token_hex

from maxd.reply_to import author_of, deleted_note, quote_block, quoted_item, with_quote
from maxd.rich_items import decode_items
from maxd.store.conversations import ConversationStore, Message
from maxd.store.runs import Run


def prompt_text(message: Message, by_id: Mapping[str, Message], nonce: str) -> str:
    """``message``'s text with the quote of what it replies to before it."""
    target = message.reply_to
    if target is None:
        return message.text
    original = by_id.get(target.message_id)
    if original is None:
        return with_quote(deleted_note(), message.text)
    item = quoted_item(decode_items(original.items_json, original.items_schema), target)
    author = author_of(original.role, original.kind, original.origin)
    block = quote_block(author, original.text, item, nonce)
    return with_quote(block, message.text)


def new_nonce() -> str:
    """A fresh nonce for one run's quote fence."""
    return token_hex(8)


def current_prompt_text(database_path: Path, run: Run, text: str) -> str:
    """The answered message's ``text`` with its quote, for a run sent no history."""
    messages = ConversationStore(database_path).list_messages(run.require_conversation_id())
    current = next(
        (message for message in messages if message.run_id == run.id and message.role == "user"),
        None,
    )
    if current is None or current.reply_to is None:
        return text
    by_id = {message.id: message for message in messages}
    return prompt_text(current, by_id, new_nonce())


def steered_prompt_texts(
    database_path: Path, conversation_id: str, message_ids: Sequence[str]
) -> list[str]:
    """Each steered message's text with its quote, in ``message_ids`` order.

    Found by the recheck of PR #569: steering sent the raw text only, so a
    reply that joined a running run lost what it replied to. One nonce
    fences every quote of one steering note.
    """
    messages = ConversationStore(database_path).list_messages(conversation_id)
    by_id = {message.id: message for message in messages}
    nonce = new_nonce()
    return [prompt_text(by_id[message_id], by_id, nonce) for message_id in message_ids]
