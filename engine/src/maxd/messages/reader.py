"""What the Messages tools need from a store of chats.

``ChatDatabase`` is the one implementation on the Mac; tests pass one over
a synthetic ``chat.db``. A Mail reader (not built) would give
``incoming_since`` the same shape, so ``one_time_code`` could look in both.
"""

from datetime import datetime
from typing import Protocol

from maxd.messages.codes import IncomingText
from maxd.messages.logic import Thread


class MessagesReader(Protocol):
    def threads(self, limit: int, per_thread: int) -> tuple[Thread, ...]: ...
    def thread(self, chat_id: str, limit: int) -> Thread | None: ...
    def incoming_since(self, since: datetime) -> tuple[IncomingText, ...]: ...
